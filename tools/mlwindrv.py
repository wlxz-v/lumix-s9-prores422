#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""mlwindrv.py - Windows USB driver & interface GUID diagnostics for LUMIX DC-S9.

Checks BOTH:
  - VID_04DA & PID_2370 (Service Mode)
  - VID_04DA & PID_FFFE (CDC-ACM Serial Console, COMx)

Crucial Windows finding verified on live DC-S9 hardware:
  Windows 10/11 automatically binds 04DA:2370 to stock `@winusb.inf` (Service=WINUSB)
  via MS_COMP_WINUSB, which lets Python WinUSB (`mlservice.py`) open the device
  immediately via GUID_DEVINTERFACE_USB_DEVICE -- WITHOUT writing `DeviceInterfaceGUIDs`
  under `Device Parameters`.
  However, Chromium WebUSB on Windows requires a WinUSB interface GUID (`DeviceInterfaceGUIDs`)
  to expose the device in `navigator.usb.requestDevice()`. Without it, Chrome/Edge shows
  "无兼容设备" even while the batch wizard works 100% cleanly!

Usage:
  python tools/mlwindrv.py                 # human report + verdict
  python tools/mlwindrv.py --json          # machine readable
  python tools/mlwindrv.py --quiet         # exit code only (0 = ready)
"""
import argparse
import ctypes
import json
import os
import sys

VID = 0x04DA
PID_SERVICE = 0x2370
PID_SERIAL = 0xFFFE
WANT_VID = "VID_04DA"
WANT_PID_SERVICE = "PID_2370"
WANT_PID_SERIAL = "PID_FFFE"

DIGCF_PRESENT = 0x00000002
DIGCF_ALLCLASSES = 0x00000004
SPDRP_DEVICEDESC = 0x00000000
SPDRP_HARDWAREID = 0x00000001
SPDRP_SERVICE = 0x00000004
SPDRP_FRIENDLYNAME = 0x0000000C
SPDRP_LOCATION_INFORMATION = 0x0000000D
CM_LOCATE_DEVNODE_NORMAL = 0x00000000
CM_PROB_NONE = 0
CM_PROB_NOT_CONFIGURED = 1
CM_PROB_DEVLOADER_FAILED = 2
CM_PROB_DISABLED = 22
CM_PROB_FAILED_INSTALL = 28

WINUSB_OK_SERVICES = {"winusb", "libusbk", "libusb0", "libusb-win32", "libusbk3"}
CLASS_DRIVER_SERVICES = {
    "usbccgp": "USB 复合设备（composite）父节点",
    "usbstor": "USB 大容量存储（存储卡被挂载为磁盘）",
    "usbvideo": "USB 视频类（UVC）",
    "usbaudio": "USB 音频类（UAC）",
    "wudfrd": "用户态驱动框架（WUDF / MTP 便携设备）",
    "mtp": "MTP 媒体传输协议（照片传输模式）",
    "hidclass": "HID 人机接口",
    "usbser": "USB CDC 串行设备（相机已处于串口模式）",
}
PROBLEM_TEXT = {
    CM_PROB_NONE: "正常",
    CM_PROB_NOT_CONFIGURED: "未配置（驱动未安装）",
    CM_PROB_DEVLOADER_FAILED: "驱动加载失败",
    CM_PROB_FAILED_INSTALL: "驱动未安装（其他设备 / 未知设备）",
    CM_PROB_DISABLED: "已被禁用",
}


def _is_windows() -> bool:
    return os.name == "nt"


def _load():
    from ctypes import wintypes

    setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
    cfgmgr = ctypes.WinDLL("cfgmgr32", use_last_error=True)

    class SP_DEVINFO_DATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("ClassGuid", ctypes.c_byte * 16),
            ("DevInst", wintypes.DWORD),
            ("Reserved", ctypes.c_void_p),
        ]

    setupapi.SetupDiGetClassDevsW.restype = wintypes.HANDLE
    setupapi.SetupDiGetClassDevsW.argtypes = [
        ctypes.c_void_p, wintypes.LPCWSTR, wintypes.HWND, wintypes.DWORD
    ]
    setupapi.SetupDiEnumDeviceInfo.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(SP_DEVINFO_DATA)
    ]
    setupapi.SetupDiGetDeviceRegistryPropertyW.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(SP_DEVINFO_DATA), wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    setupapi.SetupDiGetDeviceInstanceIdW.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(SP_DEVINFO_DATA), wintypes.LPWSTR,
        wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [wintypes.HANDLE]

    cfgmgr.CM_Locate_DevNodeW.argtypes = [
        ctypes.POINTER(wintypes.DWORD), wintypes.LPCWSTR, wintypes.DWORD
    ]
    cfgmgr.CM_Get_DevNode_Status.argtypes = [
        ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
        wintypes.DWORD, wintypes.DWORD,
    ]
    return wintypes, setupapi, cfgmgr, SP_DEVINFO_DATA


def _prop_str(setupapi, hdev, info, prop, size=1024):
    from ctypes import wintypes
    buf = ctypes.create_string_buffer(size)
    needed = wintypes.DWORD(0)
    ok = setupapi.SetupDiGetDeviceRegistryPropertyW(
        hdev, ctypes.byref(info), prop, None, buf, size, ctypes.byref(needed)
    )
    if not ok:
        return None
    raw = buf.raw[: needed.value]
    return raw.decode("utf-16-le", "ignore").rstrip("\x00")


def _hwids(raw):
    if not raw:
        return []
    return [x.strip() for x in raw.split("\x00") if x.strip()]


def _problem(cfgmgr, instance_id):
    from ctypes import wintypes
    dn = wintypes.DWORD(0)
    if cfgmgr.CM_Locate_DevNodeW(ctypes.byref(dn), instance_id, CM_LOCATE_DEVNODE_NORMAL) != 0:
        return -1, -1
    status = wintypes.DWORD(0)
    problem = wintypes.DWORD(0)
    if cfgmgr.CM_Get_DevNode_Status(ctypes.byref(status), ctypes.byref(problem), dn, 0) != 0:
        return -1, -1
    return int(status.value), int(problem.value)


def _read_dev_params(instance_id: str) -> dict:
    """Read DeviceInterfaceGUIDs / DeviceInterfaceGUID / PortName from HKLM Enum Device Parameters."""
    out = {"interface_guids": [], "port_name": None}
    if not _is_windows() or not instance_id:
        return out
    try:
        import winreg
        subkey = r"SYSTEM\CurrentControlSet\Enum\%s\Device Parameters" % instance_id
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey) as k:
            for val_name in ("DeviceInterfaceGUIDs", "DeviceInterfaceGUID"):
                try:
                    val, _vtype = winreg.QueryValueEx(k, val_name)
                    if isinstance(val, list):
                        out["interface_guids"].extend([x for x in val if x])
                    elif isinstance(val, str) and val.strip():
                        out["interface_guids"].append(val.strip())
                except FileNotFoundError:
                    pass
            try:
                pname, _ = winreg.QueryValueEx(k, "PortName")
                if isinstance(pname, str) and pname.strip():
                    out["port_name"] = pname.strip()
            except FileNotFoundError:
                pass
    except OSError:
        pass
    return out


def enumerate_devnodes():
    """Return every present USB devnode matching DC-S9 service (04DA:2370) or serial (04DA:FFFE)."""
    if not _is_windows():
        return []
    try:
        wintypes, setupapi, cfgmgr, SP_DEVINFO_DATA = _load()
    except Exception:
        return []

    hdev = setupapi.SetupDiGetClassDevsW(
        None, "USB", None, DIGCF_PRESENT | DIGCF_ALLCLASSES
    )
    if not hdev or hdev == wintypes.HANDLE(-1).value:
        return []

    out = []
    try:
        idx = 0
        while True:
            info = SP_DEVINFO_DATA()
            info.cbSize = ctypes.sizeof(SP_DEVINFO_DATA)
            if not setupapi.SetupDiEnumDeviceInfo(hdev, idx, ctypes.byref(info)):
                break
            idx += 1

            hw = _hwids(_prop_str(setupapi, hdev, info, SPDRP_HARDWAREID))
            joined = " ".join(hw).upper()
            if WANT_VID not in joined:
                continue
            if WANT_PID_SERVICE in joined:
                role = "service"
            elif WANT_PID_SERIAL in joined:
                role = "serial"
            else:
                continue

            sz = wintypes.DWORD(0)
            buf = ctypes.create_unicode_buffer(512)
            setupapi.SetupDiGetDeviceInstanceIdW(
                hdev, ctypes.byref(info), buf, 512, ctypes.byref(sz)
            )
            inst = buf.value or ""

            _status, problem = _problem(cfgmgr, inst)
            svc = _prop_str(setupapi, hdev, info, SPDRP_SERVICE) or ""
            desc = (
                _prop_str(setupapi, hdev, info, SPDRP_FRIENDLYNAME)
                or _prop_str(setupapi, hdev, info, SPDRP_DEVICEDESC)
                or ""
            )
            loc = _prop_str(setupapi, hdev, info, SPDRP_LOCATION_INFORMATION) or ""
            dp = _read_dev_params(inst)
            is_winusb = svc.strip().lower() in WINUSB_OK_SERVICES
            has_guid = bool(dp["interface_guids"])
            out.append({
                "role": role,
                "instance_id": inst,
                "description": desc,
                "service": svc,
                "hardware_ids": hw,
                "location": loc,
                "problem": problem,
                "problem_text": PROBLEM_TEXT.get(problem, "问题码 %s" % problem),
                "is_composite_child": "&MI_" in joined,
                "interface_guids": dp["interface_guids"],
                "port_name": dp["port_name"],
                "winusb_ready": is_winusb,
                "webusb_ready": is_winusb and has_guid,
            })
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)

    out.sort(key=lambda d: (0 if d["role"] == "serial" else 1, d["is_composite_child"], d["instance_id"]))
    return out


def diagnose():
    """Classify the current Windows USB driver & mode situation for DC-S9."""
    if not _is_windows():
        return {
            "platform": sys.platform,
            "applicable": False,
            "found": False,
            "winusb_ready": False,
            "webusb_ready": False,
            "serial_ready": False,
            "verdict": "not-windows",
            "verdict_text": "当前系统非 Windows，WebUSB 无需 WinUSB 驱动替换（macOS / Linux 直接可用）。",
            "devices": [],
            "actions": [],
        }

    devs = enumerate_devnodes()
    serial_devs = [d for d in devs if d["role"] == "serial"]
    svc_devs = [d for d in devs if d["role"] == "service"]

    if serial_devs:
        ports = [d["port_name"] for d in serial_devs if d.get("port_name")]
        port_hint = ", ".join(ports) if ports else "COMx"
        return {
            "platform": "windows",
            "applicable": True,
            "found": True,
            "winusb_ready": True,
            "webusb_ready": False,
            "serial_ready": True,
            "ports": ports,
            "verdict": "serial-ready",
            "verdict_text": (
                f"相机已处于调试串口模式（VID_04DA&PID_FFFE -> {port_hint}），"
                "此时已不需要第 1 步 WebUSB（点击第 1 步必然显示无兼容设备），"
                "请直接跳到第 2 步连接串口安装 ProRes！"
            ),
            "devices": devs,
            "actions": [
                f"网页端：跳过第 1 步，直接点击第 2 步「连接相机串口」并选择 {port_hint}。",
                "批处理向导：直接运行「一键启动_ProRes解锁向导.bat」会自动识别该串口。",
            ],
        }

    if not svc_devs:
        return {
            "platform": "windows",
            "applicable": True,
            "found": False,
            "winusb_ready": False,
            "webusb_ready": False,
            "serial_ready": False,
            "verdict": "absent",
            "verdict_text": (
                "Windows 上当前未检测到在线的 DC-S9 服务模式 (04DA:2370) 或串口 (04DA:FFFE) 节点。"
                "请确认相机已进入服务模式并用支持数据的 USB 3 数据线直连电脑。"
            ),
            "devices": [],
            "actions": [
                "确认相机已关机，同时按住【回放键(Playback) + AF-ON + 方向键下(Down)】拨动电源开机，松手。",
                "使用支持数据的 USB 3.0+ 数据线直连主板 USB 3 接口（不要用纯充电线或廉价 Hub）。",
                "若设备管理器出现带黄色感叹号的未知设备，再用 Zadig 为 04DA:2370 绑定 WinUSB。",
            ],
        }

    webusb_ok = [d for d in svc_devs if d["webusb_ready"]]
    if webusb_ok:
        return {
            "platform": "windows",
            "applicable": True,
            "found": True,
            "winusb_ready": True,
            "webusb_ready": True,
            "serial_ready": False,
            "verdict": "winusb-full",
            "verdict_text": "04DA:2370 已绑定 WinUSB 且具备 DeviceInterfaceGUIDs，批处理向导与浏览器 WebUSB 均可直接使用。",
            "devices": devs,
            "actions": [],
        }

    winusb_no_guid = [d for d in svc_devs if d["winusb_ready"] and not d["webusb_ready"]]
    if winusb_no_guid:
        return {
            "platform": "windows",
            "applicable": True,
            "found": True,
            "winusb_ready": True,
            "webusb_ready": False,
            "serial_ready": False,
            "verdict": "winusb-no-guid",
            "verdict_text": (
                "已定位根因：Windows 自带 winusb.inf 已将 04DA:2370 绑定为 WINUSB，"
                "但注册表 Device Parameters 缺少 DeviceInterfaceGUIDs！"
                "因此批处理向导可直接读取，而纯浏览器 WebUSB 会显示「无兼容设备」。"
            ),
            "devices": devs,
            "actions": [
                "【推荐·免装驱动】双击本地「启动网页激活器.bat」或「一键启动_ProRes解锁向导.bat」："
                "自动通过本机 WinUSB 桥接完成第 1 步（无需 Zadig）！",
                "【如坚持用纯在线网页 WebUSB】用 Zadig（Options -> List All Devices）选中 04DA:2370 -> "
                "选择 WinUSB -> Replace Driver（写入 DeviceInterfaceGUIDs）-> 拔插 USB 线重试。",
            ],
        }

    # Bound to non-WinUSB driver or missing driver
    svcs = sorted({(d["service"] or "(无驱动)").lower() for d in svc_devs})
    reasons = [CLASS_DRIVER_SERVICES.get(s, f"服务 {s}") for s in svcs]
    return {
        "platform": "windows",
        "applicable": True,
        "found": True,
        "winusb_ready": False,
        "webusb_ready": False,
        "serial_ready": False,
        "verdict": "wrong-driver",
        "verdict_text": (
            f"Windows 已看到 04DA:2370，但当前绑定的是 {', '.join(svcs)}（{'；'.join(reasons)}），"
            "不是 WinUSB 驱动，因此工具无法打开服务接口。"
        ),
        "devices": devs,
        "actions": [
            "下载 Zadig（https://zadig.akeo.ie/），菜单勾选 Options -> List All Devices。",
            "下拉列表选中 04DA:2370，右侧目标驱动选 WinUSB，点击 Replace Driver / Install Driver。",
            "完成后务必拔插一次 USB 线，再重试。",
        ],
    }


def _print_human(rep: dict):
    print("-" * 72)
    print("LUMIX DC-S9 (04DA:2370 / 04DA:FFFE) Windows USB 驱动诊断")
    print("-" * 72)
    print(f"  结论 [{rep.get('verdict')}]: {rep.get('verdict_text')}")
    for d in rep.get("devices", []):
        guids = ",".join(d.get("interface_guids") or []) or "(无 DeviceInterfaceGUIDs)"
        port = f" port={d['port_name']}" if d.get("port_name") else ""
        print(
            f"  - [{d['role']}] {d['description'] or '(无名)'} | service={d['service'] or '(无)'}"
            f"{port} | problem={d['problem_text']} | GUID={guids}"
        )
        print(f"      ID: {d['instance_id']}")
    if rep.get("actions"):
        print("\n  建议操作：")
        for i, act in enumerate(rep["actions"], 1):
            print(f"    {i}. {act}")
    print("-" * 72)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="LUMIX DC-S9 Windows USB driver & GUID diagnostics")
    ap.add_argument("--json", action="store_true", help="Output JSON report")
    ap.add_argument("--quiet", action="store_true", help="Suppress stdout; return exit code only")
    args = ap.parse_args(argv)

    rep = diagnose()
    if not args.quiet:
        if args.json:
            print(json.dumps(rep, indent=2, ensure_ascii=False))
        else:
            _print_human(rep)
    if rep.get("serial_ready") or rep.get("webusb_ready"):
        return 0
    if rep.get("winusb_ready"):
        return 1
    if rep.get("found"):
        return 2
    return 3


if __name__ == "__main__":
    sys.exit(main())
