#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""mlusb.py - find and characterise the Panasonic S9 USB identity on Windows.

The 0.3.0 installer compares the camera against VID 0x04DA / PID 0x2370 at
the DC-S9 service mode interface and refuses to continue unless exactly one match is present
("Connect exactly one S9 in temporary service mode"). A second check at
0x10000069b38 reads idVendor / idProduct / USBSpeed and aborts over USB 2.0
("Camera endpoints differ from the supported interface"), so the link speed is
part of the protocol contract, not a cosmetic warning.

Subcommands
    list            every USB device interface, marking the S9 pair
    s9              only the S9 matches, with the COM port it produced
    speed [--port]  hub-scan the port tree and read the negotiated protocol
                    (experimental: the _EX_V2 ioctl layout is best-effort)

Pure ctypes against setupapi; no pyusb.
"""
import argparse, ctypes, ctypes.wintypes as wt, struct, sys, uuid

VID, PID = 0x04DA, 0x2370
DIGCF_PRESENT, DIGCF_DEVICEINTERFACE = 0x02, 0x10
PTR = ctypes.sizeof(ctypes.c_void_p)
ERROR_NO_MORE_ITEMS = 259

setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD),
                ("Data4", ctypes.c_ubyte * 8)]

    @classmethod
    def parse(cls, text):
        u = uuid.UUID(text)
        g = cls()
        g.Data1, g.Data2, g.Data3 = u.time_low, u.time_mid, u.time_hi_version
        for i, b in enumerate(u.bytes[8:]):
            g.Data4[i] = b
        return g


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("InterfaceClassGuid", GUID),
                ("Flags", wt.DWORD), ("Reserved", ctypes.c_void_p)]

setupapi.SetupDiGetClassDevsW.restype = ctypes.c_void_p
setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wt.LPCWSTR, wt.HWND, wt.DWORD]
setupapi.SetupDiEnumDeviceInterfaces.restype = wt.BOOL
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                                 ctypes.POINTER(GUID), wt.DWORD,
                                                 ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
setupapi.SetupDiGetDeviceInterfaceDetailW.restype = wt.BOOL
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
                                                      ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD),
                                                      ctypes.c_void_p]
setupapi.SetupDiDestroyDeviceInfoList.restype = wt.BOOL
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
k32.CreateFileW.restype = ctypes.c_void_p
k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.c_void_p]
k32.DeviceIoControl.restype = wt.BOOL
k32.DeviceIoControl.argtypes = [ctypes.c_void_p, wt.DWORD, ctypes.c_void_p, wt.DWORD,
                                ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD), ctypes.c_void_p]
k32.CloseHandle.restype = wt.BOOL
k32.CloseHandle.argtypes = [ctypes.c_void_p]

USB_DEVICE_GUID = GUID.parse("A5DCBF10-6530-11D2-901F-00C04FB951ED")
USB_HUB_GUID = GUID.parse("F18A0E88-C30C-11D0-8815-00A0C906BED8")


def _interfaces(guid):
    h = setupapi.SetupDiGetClassDevsW(ctypes.byref(guid), None, None,
                                      DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if not h or h == (2 ** (8 * PTR)) - 1:
        raise OSError("SetupDiGetClassDevs failed: %d" % ctypes.get_last_error())
    did = SP_DEVICE_INTERFACE_DATA()
    did.cbSize = ctypes.sizeof(did)
    idx, out = 0, []
    try:
        while setupapi.SetupDiEnumDeviceInterfaces(h, None, ctypes.byref(guid),
                                                   idx, ctypes.byref(did)):
            need = wt.DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(h, ctypes.byref(did), None, 0,
                                                      ctypes.byref(need), None)
            if need.value:
                buf = ctypes.create_string_buffer(need.value)
                struct.pack_into("<I", buf, 0, 8 if PTR == 8 else 6)
                if setupapi.SetupDiGetDeviceInterfaceDetailW(
                        h, ctypes.byref(did), buf, need.value,
                        ctypes.byref(need), None):
                    raw = buf.raw[4:]
                    out.append(raw.decode("utf-16-le", "replace").split("\x00")[0])
            idx += 1
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(h)
    return out


def _open(path, access=0):
    h = k32.CreateFileW(path, access, 3, None, 3, 0, None)
    if not h or h == (2 ** (8 * PTR)) - 1:
        return None
    return h


def _close(h):
    if h:
        k32.CloseHandle(h)


def _ioctl(h, code, inbuf, outsize):
    out = ctypes.create_string_buffer(outsize)
    ret = wt.DWORD(0)
    ib = ctypes.create_string_buffer(inbuf, len(inbuf)) if inbuf else None
    ok = k32.DeviceIoControl(h, code, ctypes.byref(ib) if ib else None, wt.DWORD(len(inbuf) if inbuf else 0),
                             out, wt.DWORD(outsize), ctypes.byref(ret), None)
    return (out.raw[:ret.value], ret.value) if ok else (None, 0)


def _vid_pid(path):
    low = path.lower()
    for part in low.split("#"):
        if part.startswith("vid_"):
            seg = part.split("&")
            try:
                return int(seg[0][4:8], 16), int([s for s in seg if s.startswith("pid_")][0][4:8], 16)
            except (ValueError, IndexError):
                return None
    return None


def _serial_from_path(path):
    parts = path.split("#")
    return parts[2] if len(parts) > 2 else ""


def cmd_list(_a):
    paths = _interfaces(USB_DEVICE_GUID)
    print("USB device interfaces: %d" % len(paths))
    for p in paths:
        vp = _vid_pid(p)
        mark = "  <== S9" if vp == (VID, PID) else ""
        ident = "%04X:%04X" % vp if vp else "----:----"
        print("  %s  %s%s" % (ident, p, mark))


def cmd_s9(_a):
    hits = [p for p in _interfaces(USB_DEVICE_GUID) if _vid_pid(p) == (VID, PID)]
    if not hits:
        print("no camera with VID %04X PID %04X present" % (VID, PID))
        print("service mode: hold Playback + AF-ON + Down, then power on and plug USB 3")
        return
    print("S9 matches: %d" % len(hits))
    for p in hits:
        print("  path   %s" % p)
        print("  serial %s" % _serial_from_path(p))
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM")
        i = 0
        while True:
            try:
                name, value, _ = winreg.EnumValue(key, i)
            except OSError:
                break
            if "04DA" in name.upper() or "2370" in name.upper():
                print("  console port %s  (%s)" % (value, name))
            i += 1
    except OSError:
        pass


IOCTL_GET_NODE_INFORMATION = 0x00220408
IOCTL_GET_CONNECTION_EX = 0x00220448
IOCTL_GET_CONNECTION_EX_V2 = 0x0022044C


def _hub_ports(hub):
    data, n = _ioctl(hub, IOCTL_GET_NODE_INFORMATION, None, 64)
    if not data or n < 7:
        return 0
    return data[6]


def _port_device(hub, port):
    req = struct.pack("<I", port)
    data, n = _ioctl(hub, IOCTL_GET_CONNECTION_EX, req, 4096)
    if not data or n < 36:
        return None
    status = struct.unpack_from("<I", data, 32)[0]
    if status != 1:
        return None
    vid, pid = struct.unpack_from("<HH", data, 4 + 8)
    speed = data[23]
    return {"port": port, "vid": vid, "pid": pid, "speed": speed}


def _port_superspeed(hub, port):
    # USB_NODE_CONNECTION_INFORMATION_EX_V2: ConnectionIndex(4), Length(4)=16, SupportedUsbProtocols(4)=0x7, Flags(4)
    buf = struct.pack("<IIII", port, 16, 7, 0)
    data, n = _ioctl(hub, IOCTL_GET_CONNECTION_EX_V2, buf, 64)
    if not data or n < 16:
        return None
    protocols, flags = struct.unpack_from("<II", data, 8)
    return {"protocols": protocols, "superspeed": bool(flags & 1),
            "superspeed_capable": bool(flags & 2)}


def cmd_speed(_a):
    hubs = _interfaces(USB_HUB_GUID)
    print("USB hubs: %d" % len(hubs))
    found = False
    for hp in hubs:
        h = _open(hp)
        if not h:
            continue
        try:
            for port in range(1, _hub_ports(h) + 1):
                dev = _port_device(h, port)
                if not dev or (dev["vid"], dev["pid"]) != (VID, PID):
                    continue
                found = True
                v2 = _port_superspeed(h, port)
                print("  S9 on hub %s port %d  USB_SPEED=%d" % (hp, port, dev["speed"]))
                if v2:
                    print("    protocols=0x%X superspeed=%s capable=%s"
                          % (v2["protocols"], v2["superspeed"], v2["superspeed_capable"]))
                print("    Windows USB_DEVICE_SPEED: 0=low 1=full 2=high(2.0) 3=super(3.0)")
        finally:
            _close(h)
    if not found:
        print("S9 not found on any hub port (device must be enumerated, not just plugged)")


def main():
    ap = argparse.ArgumentParser(description="Panasonic S9 USB identity helper (Windows)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    sub.add_parser("s9")
    sub.add_parser("speed")
    args = ap.parse_args()
    {"list": cmd_list, "s9": cmd_s9, "speed": cmd_speed}[args.cmd](args)


if __name__ == "__main__":
    main()
