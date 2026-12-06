#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""mlconsole.py - Panasonic S9 service-mode console client for Windows.

Service mode (S9): hold Playback + AF-ON + Down, flick power on, plug USB.
Camera enumerates as VID 0x04DA / PID 0x2370 (pair compared at 0x100001a6c in
the 0.3.0 Mach-O). After RAM selector word 9340 is set to 1 the camera
re-enumerates as USB CDC-ACM: /dev/cu.usbmodem* on macOS, COMx on Windows.

Console primitives recovered from the binary (immediates in RAMActivator /
SerialConsole):
    dq %llx              dump 16 bytes; reply "ADDR: hi lo" parsed with
                         ([0-9A-Fa-f]{16}):\s*([0-9A-Fa-f]{16})\s+([0-9A-Fa-f]{16})
    eq %llx              store a quadword
    read_ow / write_ow   single word access
    sx A:\FILE           run an SD-card program
    avio_lut_read_test 0|1|2
    sleep 0.5
Native call results come back as a shell echo of
    echo S9_NATIVE_RESULT_${_STAT}
matched by S9_NATIVE_RESULT_(-?[0-9]+). Firmware identity lines:
    Modelname:\s+DC-S9   Version:\s+0210

No third-party modules: Win32 serial via ctypes.
"""
import argparse, ctypes, re, sys, time

GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL = 3, 0x80
INVALID_HANDLE = ctypes.c_void_p(-1).value
NATIVE_RE = re.compile(r"S9_NATIVE_RESULT_(-?[0-9]+)")
DUMP_RE = re.compile(r"([0-9A-Fa-f]{16}):\s*([0-9A-Fa-f]{16})\s+([0-9A-Fa-f]{16})")
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateFileW.restype = ctypes.c_void_p
k32.CreateFileW.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_void_p]
k32.CloseHandle.argtypes = [ctypes.c_void_p]
k32.GetCommState.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
k32.SetCommState.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
k32.SetCommTimeouts.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
k32.PurgeComm.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
k32.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]
k32.WriteFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p]


class DCB(ctypes.Structure):
    _fields_ = [("DCBlength", ctypes.c_ulong), ("BaudRate", ctypes.c_ulong),
                ("fBinary", ctypes.c_ulong, 1), ("fParity", ctypes.c_ulong, 1),
                ("fOutxCtsFlow", ctypes.c_ulong, 1), ("fOutxDsrFlow", ctypes.c_ulong, 1),
                ("fDtrControl", ctypes.c_ulong, 2), ("fDsrSensitivity", ctypes.c_ulong, 1),
                ("fTXContinueOnXoff", ctypes.c_ulong, 1), ("fOutX", ctypes.c_ulong, 1),
                ("fInX", ctypes.c_ulong, 1), ("fErrorChar", ctypes.c_ulong, 1),
                ("fNull", ctypes.c_ulong, 1), ("fRtsControl", ctypes.c_ulong, 2),
                ("fAbortOnError", ctypes.c_ulong, 1), ("fDummy2", ctypes.c_ulong, 17),
                ("wReserved", ctypes.c_ushort), ("XonLim", ctypes.c_ushort),
                ("XoffLim", ctypes.c_ushort), ("ByteSize", ctypes.c_ubyte),
                ("Parity", ctypes.c_ubyte), ("StopBits", ctypes.c_ubyte),
                ("XonChar", ctypes.c_char), ("XoffChar", ctypes.c_char),
                ("ErrorChar", ctypes.c_char), ("EofChar", ctypes.c_char),
                ("EvtChar", ctypes.c_char), ("wReserved1", ctypes.c_ushort)]


class COMMTIMEOUTS(ctypes.Structure):
    _fields_ = [("ReadIntervalTimeout", ctypes.c_ulong),
                ("ReadTotalTimeoutMultiplier", ctypes.c_ulong),
                ("ReadTotalTimeoutConstant", ctypes.c_ulong),
                ("WriteTotalTimeoutMultiplier", ctypes.c_ulong),
                ("WriteTotalTimeoutConstant", ctypes.c_ulong)]


def list_ports():
    out = []
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM")
        i = 0
        while True:
            try:
                name, value, _ = winreg.EnumValue(key, i)
            except OSError:
                break
            out.append((value, name))
            i += 1
    except OSError:
        pass
    return out


class Console(object):
    def __init__(self, port, baud=115200, trace=True):
        self.port, self.baud, self.trace = port, baud, trace
        path = "\\\\.\\" + port
        self.h = k32.CreateFileW(path, GENERIC_READ | GENERIC_WRITE, 0, None,
                                 OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None)
        if self.h == INVALID_HANDLE:
            raise OSError("CreateFile(%s) failed: %d" % (path, ctypes.get_last_error()))
        dcb = DCB()
        dcb.DCBlength = ctypes.sizeof(DCB)
        if not k32.GetCommState(ctypes.c_void_p(self.h), ctypes.byref(dcb)):
            raise OSError("GetCommState failed")
        dcb.BaudRate = baud
        dcb.ByteSize, dcb.Parity, dcb.StopBits = 8, 0, 0
        dcb.fBinary, dcb.fParity = 1, 0
        dcb.fOutxCtsFlow = dcb.fOutxDsrFlow = dcb.fOutX = dcb.fInX = 0
        dcb.fDtrControl = dcb.fRtsControl = 1
        if not k32.SetCommState(ctypes.c_void_p(self.h), ctypes.byref(dcb)):
            raise OSError("SetCommState failed (baud %d)" % baud)
        k32.SetCommTimeouts(ctypes.c_void_p(self.h),
                            ctypes.byref(COMMTIMEOUTS(20, 0, 100, 0, 1000)))
        k32.PurgeComm(ctypes.c_void_p(self.h), 0x000F)

    def close(self):
        if self.h != INVALID_HANDLE:
            k32.CloseHandle(ctypes.c_void_p(self.h))
            self.h = INVALID_HANDLE

    def write(self, data):
        if isinstance(data, str):
            data = data.encode("ascii", "replace")
        n = ctypes.c_ulong()
        buf = ctypes.create_string_buffer(data, len(data))
        if not k32.WriteFile(ctypes.c_void_p(self.h), buf, len(data), ctypes.byref(n), None):
            raise OSError("WriteFile failed")
        return n.value

    def read(self, timeout=2.0, idle=0.25):
        end, last, chunks = time.time() + timeout, time.time(), []
        while time.time() < end:
            buf = ctypes.create_string_buffer(4096)
            n = ctypes.c_ulong()
            ok = k32.ReadFile(ctypes.c_void_p(self.h), buf, 4096, ctypes.byref(n), None)
            if ok and n.value:
                chunks.append(buf.raw[:n.value])
                last = time.time()
            elif chunks and time.time() - last > idle:
                break
            else:
                time.sleep(0.02)
        return b"".join(chunks)

    def command(self, text, timeout=2.0, idle=0.25):
        self.write(text + "\r")
        out = self.read(timeout, idle)
        if self.trace:
            print(">>> %s" % text)
            print(out.decode("utf-8", "replace").rstrip())
        return out


def cmd_ports(_a):
    ports = list_ports()
    if not ports:
        print("no COM ports registered")
        return
    for name, desc in ports:
        print("%-8s %s" % (name, desc))


def cmd_probe(a):
    c = Console(a.port, a.baud)
    try:
        c.command("", timeout=1.0)
        for probe in ("ver", "version", "model"):
            if re.search(r"Modelname:\s+DC-S9", c.command(probe, 1.5).decode("utf-8", "replace")):
                print("DC-S9 identified via '%s'" % probe)
                return
        print("no DC-S9 identity line seen")
    finally:
        c.close()


def cmd_cmd(a):
    c = Console(a.port, a.baud)
    try:
        c.command(a.text, timeout=a.timeout)
    finally:
        c.close()


def cmd_dq(a):
    c = Console(a.port, a.baud)
    try:
        addr = int(a.address, 0)
        for i in range(a.count):
            cur = addr + 16 * i
            m = DUMP_RE.search(c.command("dq %x " % cur, 1.5).decode("utf-8", "replace"))
            if m:
                print("%016x  %016x %016x" % (int(m.group(1), 16),
                                              int(m.group(2), 16), int(m.group(3), 16)))
            else:
                print("%016x  <no dump line>" % cur)
    finally:
        c.close()


def cmd_eq(a):
    c = Console(a.port, a.baud)
    try:
        addr = int(a.address, 0)
        c.command("eq %x %x" % (addr, int(a.value, 0)))
        print(c.command("dq %x " % addr, 1.5).decode("utf-8", "replace"))
    finally:
        c.close()


def cmd_sx(a):
    c = Console(a.port, a.baud)
    try:
        target = a.file
        if not (len(target) >= 3 and target[1:3] in (":\\", ":/")):
            target = "A:\\" + target.lstrip("\\/")
        c.command("sx " + target, timeout=a.timeout)
    finally:
        c.close()


def cmd_native(a):
    marker = "S9_NATIVE_RESULT_" + "${_STAT}"
    c = Console(a.port, a.baud)
    try:
        c.command(a.command_text, timeout=a.timeout)
        out = c.command("echo " + marker, 1.5).decode("utf-8", "replace")
        m = NATIVE_RE.search(out)
        if not m:
            out += c.read(1.5).decode("utf-8", "replace")
            m = NATIVE_RE.search(out)
        print("native result: %s" % (m.group(1) if m else "not returned"))
    finally:
        c.close()


def cmd_listen(a):
    """Stream everything the console prints for N seconds; optionally send one command first."""
    c = Console(a.port, a.baud, trace=False)
    rx = re.compile(a.grep) if a.grep else None
    raw = bytearray()
    fh = open(a.out, "wb") if a.out else None
    t0 = time.time()
    pending = ""
    try:
        if a.send:
            c.write(a.send + "\r")
            print(">>> %s" % a.send)
        while time.time() - t0 < a.seconds:
            chunk = c.read(0.5, 0.2)
            if not chunk:
                continue
            raw += chunk
            if fh:
                fh.write(chunk)
                fh.flush()
            text = pending + chunk.decode("utf-8", "replace")
            lines = text.split("\n")
            pending = lines.pop()
            for ln in lines:
                ln = ln.rstrip("\r")
                if rx is None or rx.search(ln):
                    print(ln)
                    sys.stdout.flush()
        if pending and (rx is None or rx.search(pending)):
            print(pending)
    except KeyboardInterrupt:
        pass
    finally:
        c.close()
        if fh:
            fh.close()
        if a.out:
            print("[listen] %d bytes -> %s" % (len(raw), a.out))


def main():
    ap = argparse.ArgumentParser(description="Magic Lumix camera console client (Windows)")
    ap.add_argument("--port", default=None, help="COMx, default: first USB CDC port")
    ap.add_argument("--baud", type=int, default=115200)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("ports")
    sub.add_parser("probe")
    p = sub.add_parser("cmd"); p.add_argument("text"); p.add_argument("--timeout", type=float, default=3.0)
    p = sub.add_parser("dq"); p.add_argument("address"); p.add_argument("--count", type=int, default=1)
    p = sub.add_parser("eq"); p.add_argument("address"); p.add_argument("value")
    p = sub.add_parser("sx"); p.add_argument("file"); p.add_argument("--timeout", type=float, default=30.0)
    p = sub.add_parser("native"); p.add_argument("command_text"); p.add_argument("--timeout", type=float, default=20.0)
    p = sub.add_parser("listen"); p.add_argument("--seconds", type=float, default=20.0); p.add_argument("--grep", default=None); p.add_argument("--out", default=None); p.add_argument("--send", default=None)
    args = ap.parse_args()
    if args.cmd == "ports":
        return cmd_ports(args)
    if not args.port:
        ports = list_ports()
        cdc = [n for n, d in ports if "usb" in d.lower() or "modem" in d.lower()]
        args.port = cdc[0] if cdc else (ports[0][0] if ports else None)
        if not args.port:
            sys.exit("no COM port found; enter service mode and reconnect USB")
    {"probe": cmd_probe, "cmd": cmd_cmd, "dq": cmd_dq, "eq": cmd_eq,
     "sx": cmd_sx, "native": cmd_native, "listen": cmd_listen}[args.cmd](args)


if __name__ == "__main__":
    main()
