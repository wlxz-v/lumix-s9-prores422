#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""mlwindrv.py - Windows USB driver diagnostics for LUMIX DC-S9 (VID_04DA & PID_2370).

Chrome/Edge expose a device to WebUSB on Windows ONLY when its devnode is bound to
WinUSB / libusbK / libusb0 / libusb-win32 (a so-called "WinUSB-compatible" driver).
Stock Panasonic enumeration binds usbccgp (composite) plus mass-storage / MTP class
drivers, which Chrome cannot open -- the device therefore never appears in the
requestDevice() picker even though Windows sees it fine.

macOS has no such restriction (IOKit opens vendor-specific interfaces directly),
which is exactly why the web activator works on macOS and fails on Windows.

This module enumerates every present USB devnode, matches VID_04DA&PID_2370 (and its
composite child interfaces MI_xx), reads the bound service name and the CM problem
code, and returns a classification plus ready-to-print operator guidance.

Usage:
  python tools/mlwindrv.py                 # human report + verdict
  python tools/mlwindrv.py --json          # machine readable
  python tools/mlwindrv.py --quiet         # exit code only (0 = WinUSB ready)
"""
import argparse
import json
import os
import sys

VID = 0x04DA
PID = 0x2370
WANT_VID = "VID_04DA"
WANT_PID = "PID_2370"

# SetupAPI / CfgMgr32 constants
DIGCF_PRESENT = 0x00000002
DIGCF_ALLCLASSES = 0x00000004
SPDRP_DEVICEDESC = 0x00000000
SPDRP_HARDWAREID = 0x00000001
SPDRP_SERVICE = 0x00000004
SPDRP_CLASS = 0x00000007
SPDRP_CLASSGUID = 0x00000008
SPDRP_FRIENDLYNAME = 0x0000000C
SPDRP_LOCATION_INFORMATION = 0x0000000D
SPDRP_ENUMERATOR_NAME = 0x00000016
CM_LOCATE_DEVNODE_NORMAL = 0x00000000
CM_PROB_NOT_CONFIGURED = 1
CM_PROB_DEVLOADER_FAILED = 2
CM_PROB_FAILED_INSTALL = 28
CM_PROB_DISABLED = 22
CM_PROB_NONE = 0

# Service names that a Chromium browser (WebUSB) is able to open on Windows.
WINUSB_OK_SERVICES = {"winusb", "libusbk", "libusb0", "libusb-win32", "libusbk3"}
# Services that mean "Windows owns the device with a class driver" -> invisible to WebUSB.
CLASS_DRIVER_SERVICES = {
    "usbccgp": "USB 复合设备（composite）父节点，Chrome 无法直接打开",
    "usbstor": "USB 大容量存储（存储卡被 Windows 挂载为磁盘）",
    "usbvideo": "USB 视频类（UVC）",
    "usbaudio": "USB 音频类（UAC）",
    "usbprint": "USB 打印类",
    "wudfrd": "用户态驱动框架（WUDF / MTP 便携设备）",
    "mtp": "MTP 媒体传输协议（相机照片传输模式）",
    "usbhub": "USB 集线器",
    "hidclass": "HID 人机接口",
    "usbser": "USB CDC 串口（相机已处于串口模式）",
    "cdc": "USB CDC 类驱动",
}

PROBLEM_TEXT = {
    CM_PROB_NONE: "正常",
    CM_PROB_NOT_CONFIGURED: "未配置（驱动未安装）",
    CM_PROB_DEVLOADER_FAILED: "驱动加载失败",
    CM_PROB_FAILED_INSTALL: "驱动未安装（设备管理器中的『其他设备 / 未知设备』）",
    CM_PROB_DISABLED: "已被禁用",
}


def _is_windows() -> bool:
    return os.name == "nt"


def _load():
    """Late-bind SetupAPI / CfgMgr32 so the module imports cleanly on macOS & Linux."""
    import ctypes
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
    return ctypes, wintypes, setupapi, cfgmgr, SP_DEVINFO_DATA


def _prop_str(setupapi, hdev, info, prop, size=1024):
    import ctypes
    from ctypes import wintypes
    buf = ctypes.create_string_buffer(size)
    needed = wintypes.DWORD(0)
    ok = setupapi.SetupDiGetDeviceRegistryPropertyW(
        hdev, ctypes.byref(info), prop, None, buf, size, ctypes.byref(needed)
    )
    if not ok:
        return None
    raw = buf.raw[: needed.value]
    # REG_MULTI_SZ (hardware ids) is NUL-separated UTF-16LE
    txt = raw.decode("utf-16-le", "ignore")
    return txt.rstrip("\x00")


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


def enumerate_devnodes():
    """Return every present USB devnode whose hardware id matches VID_04DA&PID_2370."""
    if not _is_windows():
        return []
    try:
        ctypes, wintypes, setupapi, cfgmgr, SP_DEVINFO_DATA = _load()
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
            if WANT_VID not in joined or WANT_PID not in joined:
                continue

            # Instance id
            sz = wintypes.DWORD(0)
            buf = ctypes.create_unicode_buffer(512)
            setupapi.SetupDiGetDeviceInstanceIdW(
                hdev, ctypes.byref(info), buf, 512, ctypes.byref(sz)
            )
            inst = buf.value or ""

            status, problem = _problem(cfgmgr, inst)
            svc = _prop_str(setupapi, hdev, info, SPDRP_SERVICE) or ""
            desc = (
                _prop_str(setupapi, hdev, info, SPDRP_FRIENDLYNAME)
                or _prop_str(setupapi, hdev, info, SPDRP_DEVICEDESC)
                or ""
            )
            loc = _prop_str(setupapi, hdev, info, SPDRP_LOCATION_INFORMATION) or ""
            out.append({
                "instance_id": inst,
                "description": desc,
                "service": svc,
                "hardware_ids": hw,
                "location": loc,
                "problem": problem,
                "problem_text": PROBLEM_TEXT.get(problem, "问题码 %s" % problem),
                "is_composite_child": "&MI_" in joined,
                "winusb_ready": svc.strip().lower() in WINUSB_OK_SERVICES,
            })
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)

    out.sort(key=lambda d: (d["is_composite_child"], d["instance_id"]))
    return out


def diagnose():
    """Classify the current Windows USB driver situation for 04DA:2370."""
    if not _is_windows():
        return {
            "platform": sys.platform,
            "applicable": False,
            "found": False,
            "winusb_ready": False,
            "verdict": "not-windows",
            "verdict_text": "当前系统非 Windows，WebUSB 无需 WinUSB 驱动替换（macOS 直接可用）。",
            "devices": [],
            "actions": [],
        }

    devs = enumerate_devnodes()
    if not devs:
        return {
            "platform": "windows",
            "applicable": True,
            "found": False,
            "winusb_ready": False,
            "verdict": "absent",
            "verdict_text": (
                "Windows 上完全没有看到 VID_04DA / PID_2370 的任何节点。"
                "相机要么没进服务模式、要么线/口不通、要么被系统静默吞掉。"
            ),
            "devices": [],
            "actions": [
                "确认相机已关机，然后同时按住【回放 + AF-ON + 方向下】再拨电源开关开机，松手。",
                "确认用的是支持数据的 USB-C 线（不是纯充电线），并直接插主板后置 USB 口，不要过 Hub。",
                "换一根线 / 换一个口再试；必要时换一台电脑排除线材与端口。",
                "若设备管理器里出现『其他设备 / 未知设备』带黄色感叹号，那正是它 —— 按下面 Zadig 流程绑定 WinUSB。",
            ],
        }

    ready = [d for d in devs if d["winusb_ready"]]
    if ready:
        return {
            "platform": "windows",
            "applicable": True,
            "found": True,
            "winusb_ready": True,
            "verdict": "ready",
            "verdict_text": "已绑定 WinUSB 兼容驱动，Chrome/Edge 的 WebUSB 可以直接看到设备。",
            "devices": devs,
            "actions": [],
        }

    services = {d["service"].strip().lower() for d in devs if d["service"]}
    only_composite = services <= {"usbccgp"} and services
    uninstalled = any(d["problem"] in (CM_PROB_FAILED_INSTALL, CM_PROB_NOT_CONFIGURED) for d in devs)

    if uninstalled:
        verdict = "uninstalled"
        text = "设备已被 Windows 枚举，但驱动未安装（设备管理器里应为『其他设备』）。必须手工绑定 WinUSB。"
    elif only_composite:
        verdict = "composite"
        text = ("设备以 USB 复合设备（usbccgp）形式挂载，子接口被存储 / MTP 类驱动占用；"
                "Chrome 在 Windows 上只能打开绑定 WinUSB 的接口，所以 WebUSB 列表为空。")
    else:
        verdict = "class-driver"
        text = ("设备被 Windows 类驱动占用（%s）。Chrome 在 Windows 上无法打开非 WinUSB 设备，"
                "所以 WebUSB 申请设备时看不到它。" % "、".join(sorted(services)))

    return {
        "platform": "windows",
        "applicable": True,
        "found": True,
        "winusb_ready": False,
        "verdict": verdict,
        "verdict_text": text,
        "devices": devs,
        "actions": [
            "下载 Zadig（https://zadig.akeo.ie/ ，单文件免安装），相机保持服务模式并插好。",
            "Zadig 菜单 Options → 勾选 List All Devices（否则可能看不到它）。",
            "在下拉列表里选中 04DA:2370（可能显示为『Composite Device』或『Unknown Device』）。",
            "右侧目标驱动选择 WinUSB，点 Replace Driver / Install Driver，等待完成。",
            "拔插一次 USB 线让新驱动生效，然后回到浏览器点『连接并只读校验』。",
            "做完本流程后如需恢复原厂驱动：设备管理器 → 该设备右键 → 卸载设备 → 勾选删除驱动 → 拔插重插。",
        ],
    }


def _print_human(rep):
    line = "-" * 72
    print(line)
    print("LUMIX DC-S9 (04DA:2370) Windows USB 驱动诊断")
    print(line)
    if not rep["applicable"]:
        print("  " + rep["verdict_text"])
        return
    if not rep["found"]:
        print("  [未发现设备] " + rep["verdict_text"])
    else:
        print("  [发现 %d 个匹配节点]" % len(rep["devices"]))
        for d in rep["devices"]:
            flag = "OK " if d["winusb_ready"] else "!! "
            print("  %s%s" % (flag, d["instance_id"]))
            print("      描述 : %s" % (d["description"] or "(无)"))
            print("      服务 : %s" % (d["service"] or "(未绑定)"))
            print("      状态 : %s" % d["problem_text"])
        print()
        print("  结论 : " + rep["verdict_text"])
    if rep["actions"]:
        print()
        print("  处理步骤：")
        for i, a in enumerate(rep["actions"], 1):
            print("    %d. %s" % (i, a))
    print(line)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Diagnose Windows USB driver binding for LUMIX DC-S9 (04DA:2370)."
    )
    ap.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    ap.add_argument("--quiet", action="store_true",
                    help="No output; exit 0 only when a WinUSB-compatible binding exists")
    args = ap.parse_args(argv)

    rep = diagnose()
    if args.quiet:
        return 0 if rep.get("winusb_ready") else 1
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 0
    _print_human(rep)
    return 0 if (not rep["applicable"] or rep["winusb_ready"]) else 3


if __name__ == "__main__":
    sys.exit(main())
