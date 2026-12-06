#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""quick_unlock.py — LUMIX DC-S9 (FW 0210) 纯原厂裸机一键 ProRes 422 / 422 HQ 交互式解锁向导

专为 100% 原厂未激活的 LUMIX DC-S9 (FW 0210) 机身设计：
  - 100% 纯 RAM 运行，零 Flash / eMMC 写入，关机或拔电池即完全恢复原厂。
  - 自动引导「服务模式 USB (04DA:2370) -> RAM-only 9340=1 开启串口 -> 重插 USB 自动识别 COMx ->
    核验 DC-S9 / 0210 -> 安装智能分流派发器 + 4K Bank-7 补丁 -> 拔线机内原生菜单自由切换」。
  - 默认推荐「原生菜单分流模式 (Split 422 / Split HQ)」：
      * 相机选 MOV 422/10-L  -> 自动录制 Apple ProRes 422 / 422 HQ
      * 相机选 MOV 420/10-L  -> 保持 100% 原厂 HEVC MOV
      * 相机选 MP4 / MP4 Lite -> 保持 100% 原厂 MP4
    配合机顶 C1 / C2 自定义档位，拔掉 USB 线后拨一下转盘即可在「原厂 MOV」与「ProRes」间秒切！

纯 Python 3 标准库实现（零第三方 pip 依赖，直接复用同目录 mlusb / mlservice / mlconsole / mlprores）。
"""
import argparse
import os
import re
import struct
import sys
import time

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

import mlconsole  # noqa: E402
import mlprores as mp  # noqa: E402
import mlservice  # noqa: E402
import mlusb  # noqa: E402
import mlwindrv  # noqa: E402

POLICY_CHOICES = [
    ("1", "split-422", "菜单分流 - ProRes 422 [推荐]",
     "MOV 422/10-L -> ProRes 422  |  MOV 420/10-L & MP4 -> 原厂"),
    ("2", "split-hq", "菜单分流 - ProRes 422 HQ [推荐]",
     "MOV 422/10-L -> ProRes 422 HQ  |  MOV 420/10-L & MP4 -> 原厂"),
    ("3", "split-dual", "双轨分流 - 422 + HQ 同时可用",
     "MOV 420/10-L -> ProRes 422  |  MOV 422/10-L -> ProRes 422 HQ  |  MP4 -> 原厂"),
    ("4", "422", "全局 ProRes 422 (所有 MOV 10-bit)",
     "所有 MOV 10-bit -> ProRes 422  |  MP4 -> 原厂"),
    ("5", "hq", "全局 ProRes 422 HQ (所有 MOV 10-bit)",
     "所有 MOV 10-bit -> ProRes 422 HQ  |  MP4 -> 原厂"),
    ("6", "off", "暂停拦截 (100% 原厂透传)",
     "保留内存钩子但全部透传原厂编码，随时可一键恢复"),
]


def _line(ch="=", width=72):
    print(ch * width)


def _banner():
    _line("=")
    print("  LUMIX DC-S9 (FW 0210) Apple ProRes 422 / 422 HQ 一键解锁向导")
    print("  100% 纯 RAM 运行 · 零闪存/eMMC写入 · 支持纯原厂裸机 · 机内菜单可选")
    _line("=")


def detect_service_usb():
    """Return list of WinUSB device paths matching DC-S9 Service Mode (04DA:2370)."""
    try:
        return [
            p for p in mlusb._interfaces(mlusb.USB_DEVICE_GUID)
            if mlusb._vid_pid(p) == (mlusb.VID, mlusb.PID)
        ]
    except Exception:
        return []


def detect_com_ports():
    """Return list of (port_name, desc) sorted with USB/CDC-ACM ports first."""
    ports = mlconsole.list_ports()
    def _rank(item):
        _, desc = item
        dl = desc.lower()
        return (0 if ("usb" in dl or "modem" in dl or "cdc" in dl) else 1, item[0])
    return sorted(ports, key=_rank)


def probe_s9_console(port: str):
    """Try opening COM port and confirming DC-S9 FW 0210 identity. Returns (ok, text)."""
    c = None
    try:
        c = mlconsole.Console(port, 115200, trace=False)
        mp._cmd(c, "", 0.4)
        ver = mp._cmd(c, "version", 0.9)
        if "DC-S9" in ver and "0210" in ver:
            return True, ver.strip()
        # Try once more in case first reply was still settling
        ver2 = mp._cmd(c, "version", 0.9)
        if "DC-S9" in ver2 and "0210" in ver2:
            return True, ver2.strip()
        return False, (ver + ver2).strip()
    except Exception as e:
        return False, str(e)
    finally:
        if c is not None:
            c.close()


def find_active_s9_port(preferred_port=None):
    """Find a COM port that responds with Modelname: DC-S9 & Version: 0210."""
    candidates = []
    if preferred_port:
        candidates.append((preferred_port, "user-specified"))
    else:
        candidates = detect_com_ports()
    for port, desc in candidates:
        ok, info = probe_s9_console(port)
        if ok:
            return port, info
    return None, None


def guide_service_mode_activation():
    """Step 1: Probe 04DA:2370 over WinUSB and set RAM-only word 9340=1, then wait for COMx."""
    _line("-")
    print("[阶段 1/3] 检测到相机处于服务模式 (VID 0x04DA / PID 0x2370)")
    print("  即将执行只读握手校验（核对 DSCD641 与 9340 初始状态）...")
    with mlservice.open_single_s9() as dev:
        st = mlservice.read_probe_state(dev)
        if st["model_id"] != "DSCD641":
            raise RuntimeError(f"机型识别不匹配: {st['model_id']!r} != 'DSCD641'，已中止。")
        if st["w_10"] != 0 or st["w_11"] != 0:
            raise RuntimeError(
                f"EEPROM 保存区 word 9340 非原厂零值 (0x{st['w_10']:04X}/0x{st['w_11']:04X})，为安全起见中止。"
            )
        if st["w_live"] == 1:
            print("\n  [提示] RAM word 9340 已经是 0x0001（串口已开启）。")
        elif st["w_live"] != 0:
            raise RuntimeError(f"RAM word 9340 为异常值 0x{st['w_live']:04X}，已中止。")
        else:
            print("\n  只读校验通过！即将仅修改内存 RAM word 9340 = 1（0 字节闪存写入）。")
            ans = input("  确认开启临时调试串口？输入 y 回车继续 [Y/n]: ").strip().lower()
            if ans not in ("", "y", "yes"):
                print("  已取消操作。")
                return None

            ack = dev.exchange(mlservice.pkt_selector(1), 0x01)
            if ack != b"\x00" * 10:
                raise RuntimeError(f"selector 返回非零 ACK: {ack.hex(' ')}")

            after_live = dev.read_cbw(mlservice.pkt_config(0x10, True))
            expected_live = bytearray(st["cfg_live"])
            expected_live[0x680] = 0x01
            expected_live[0x681] = 0x00
            if after_live != bytes(expected_live):
                raise RuntimeError("RAM 写后逐字节比对失败，中止！")

            after_10 = dev.read_cbw(mlservice.pkt_config(0x10, False))
            after_11 = dev.read_cbw(mlservice.pkt_config(0x11, False))
            if after_10 != st["cfg_10"] or after_11 != st["cfg_11"]:
                raise RuntimeError("EEPROM 保存区发生意外变化，中止！")

            print("  [校验通过] 仅修改了 RAM 偏移 0x680 (9340=1)，EEPROM 0x10/0x11 零改动！")

    before_ports = {p for p, _ in detect_com_ports()}
    _line("-")
    print("[阶段 2/3] 请保持相机【不要关机】，拔掉再重新插上 USB-C 线！")
    print("  正在自动等待 DC-S9 虚拟串口 (COMx) 上线（按 Ctrl+C 可中止）...")

    deadline = time.time() + 90.0
    while time.time() < deadline:
        cur_ports = detect_com_ports()
        # Check newly arrived ports first, then all USB/CDC ports
        ordered = [p for p, _ in cur_ports if p not in before_ports] + [
            p for p, _ in cur_ports if p in before_ports
        ]
        for port in ordered:
            ok, _info = probe_s9_console(port)
            if ok:
                print(f"\n  [已连接] 自动识别到 DC-S9 FW 0210 控制台串口：{port}")
                return port
        time.sleep(0.8)

    raise TimeoutError("等待 90 秒未检测到 DC-S9 COM 串口，请检查 USB 线并重试。")


def wait_for_camera(preferred_port=None):
    """Detect either active COMx console or Service Mode 04DA:2370 interactively."""
    while True:
        print("\n正在扫描已连接的 LUMIX DC-S9...")
        port, _ver = find_active_s9_port(preferred_port)
        if port:
            print(f"  [已就绪] 检测到 DC-S9 FW 0210 控制台：{port}")
            return port

        usb_hits = detect_service_usb()
        if len(usb_hits) == 1:
            return guide_service_mode_activation()
        if len(usb_hits) > 1:
            print(f"  [警告] 检测到 {len(usb_hits)} 台 04DA:2370 设备，请只保留 1 台 DC-S9 后重试。")

        _line("-")
        print("未检测到处于串口模式或服务模式的 DC-S9。请按以下 3 步操作：")
        print("  1. 确认相机为 LUMIX DC-S9 且固件版本为 Ver 2.1 (0210)，关机状态。")
        print("  2. 同时按住机身背面【回放键(Playback) + AF-ON + 方向键下(Down)】，拨动电源开关开机，松开按键。")
        print("  3. 用 USB-C 数据线连接相机与电脑。")
        _line("-")

        # Windows driver audit: distinguishes "camera not in service mode" from
        # "camera IS there but bound to a class driver Chrome/Python cannot open".
        rep = mlwindrv.diagnose()
        if rep.get("found"):
            mlwindrv._print_human(rep)
            if not rep.get("winusb_ready"):
                print("  [关键] 相机已在 Windows 上枚举，但没绑 WinUSB ——")
                print("         这就是『设备管理器里能看到、网页和向导却认不到』的原因。")
                print("         请严格按上面 Zadig 步骤操作后，拔插 USB 线再重试。")
                _line("-")
        elif rep.get("applicable"):
            print("  [驱动自检] Windows 上未发现 04DA:2370 节点：相机尚未进入服务模式，或线/口不通。")
            print("             （确认按键组合与数据线后重试；若设备管理器出现黄色感叹号项，")
            print("               说明已是它，只是没驱动 —— 用 Zadig 绑 WinUSB 即可。）")
            _line("-")
        cmd = input("准备好后按 [回车] 重新扫描（也可直接输入 COM 号如 COM4，或输入 q 退出）: ").strip()
        if cmd.lower() in ("q", "quit", "exit"):
            return None
        if re.match(r"^com\d+$", cmd, re.IGNORECASE):
            preferred_port = cmd.upper()


def prompt_policy():
    """Ask user to pick a recording policy (default: split-422)."""
    _line("-")
    print("[阶段 3/3] 请选择机内菜单录制策略（强烈推荐 1 或 2，可与原厂 MOV 共存）：")
    for key, code, title, desc in POLICY_CHOICES:
        print(f"  [{key}] {title}  ({code})")
        print(f"      {desc}")
    _line("-")
    while True:
        sel = input("请输入序号 [默认 1 = 菜单分流 ProRes 422]: ").strip() or "1"
        for key, code, title, _desc in POLICY_CHOICES:
            if sel == key or sel.lower() == code:
                return code, title
        print("  输入无效，请输入 1~6。")


def prompt_res_scope(default_fhd_only=False):
    """Ask user whether to enable FHD+4K+C4K (default) or FHD-only."""
    if default_fhd_only:
        return mp.FHD_ONLY_RES_MASK, False
    print("\n选择解锁分辨率范围：")
    print("  [1] FHD + UHD 4K + C4K（默认推荐，含 Preset4 Bank-7 4K 内存池单指令补丁）")
    print("  [2] 仅 FHD 1080p（最保守模式，不打 4K 补丁）")
    sel = input("请输入序号 [默认 1]: ").strip() or "1"
    if sel == "2":
        return mp.FHD_ONLY_RES_MASK, False
    return mp.DEFAULT_RES_MASK, True


def print_usage_tips(level_code: str):
    _line("=")
    print("  解锁完成！现在你可以直接【拔掉 USB 线】开始拍摄（保持相机开机）。")
    _line("-")
    if level_code == "split-422":
        print("  相机原生菜单切换方式（当前：菜单分流 ProRes 422）：")
        print("    - 想录 Apple ProRes 422 -> 相机菜单选 MOV 422/10-L（FHD / 4K / C4K）")
        print("    - 想录原厂普通 MOV      -> 相机菜单选 MOV 420/10-L")
        print("    - 想录原厂 MP4          -> 相机菜单选 MP4 / MP4 Lite")
    elif level_code == "split-hq":
        print("  相机原生菜单切换方式（当前：菜单分流 ProRes 422 HQ）：")
        print("    - 想录 Apple ProRes 422 HQ -> 相机菜单选 MOV 422/10-L（FHD / 4K / C4K）")
        print("    - 想录原厂普通 MOV         -> 相机菜单选 MOV 420/10-L")
        print("    - 想录原厂 MP4             -> 相机菜单选 MP4 / MP4 Lite")
    elif level_code == "split-dual":
        print("  相机原生菜单切换方式（当前：双轨 ProRes）：")
        print("    - 想录 Apple ProRes 422    -> 相机菜单选 MOV 420/10-L")
        print("    - 想录 Apple ProRes 422 HQ -> 相机菜单选 MOV 422/10-L")
        print("    - 想录原厂 MP4             -> 相机菜单选 MP4 / MP4 Lite")
    elif level_code in ("422", "hq"):
        q = "ProRes 422 HQ" if level_code == "hq" else "ProRes 422"
        print(f"  相机原生菜单切换方式（当前：全局 {q}）：")
        print(f"    - 所有 MOV 10-bit (FHD/4K/C4K) -> {q}")
        print("    - 想录原厂视频                 -> 切换为 MP4 / MP4 Lite")
    else:
        print("  当前已设为暂停拦截 (OFF)，所有档位均为原厂编码。")
    print("")
    print("  [进阶技巧] 建议把「MOV 420/10-L」存到机顶 C1，把「MOV 422/10-L」存到 C2，")
    print("             拔掉 USB 后拨动物理转盘即可在原厂 MOV 与 ProRes 间 0.5 秒切换！")
    print("  [存储卡提示] 4K/C4K ProRes 码率约 540~811 Mbps，强烈建议 V90 SDXC 卡。")
    print("  [恢复原厂] 关机或拔电池即 100% 恢复原厂；也可在本向导中选 [3] 立即无损卸载。")
    _line("=")


def run_install(port: str, level_code: str, res_mask: int, enable_4k: bool):
    ns = argparse.Namespace(
        level=level_code,
        force=None,
        res_mask=hex(res_mask),
        all_res=False,
        no_4k_patch=not enable_4k,
        port=port,
    )
    mp.cmd_install(ns)


def run_mode(port: str, level_code: str):
    ns = argparse.Namespace(level=level_code, force=None, port=port)
    mp.cmd_mode(ns)


def run_status(port: str):
    ns = argparse.Namespace(port=port)
    mp.cmd_status(ns)


def run_uninstall(port: str):
    ns = argparse.Namespace(port=port)
    mp.cmd_uninstall(ns)


def interactive_session(port: str, current_level: str):
    """Post-install live control loop."""
    while True:
        print("\n实时控制菜单（当前串口：%s）:" % port)
        print("  [1] 实时切换录制策略（分流 422 / 分流 HQ / 双轨 / 全局 / 暂停）")
        print("  [2] 读取实时状态与遥测（查看最近一次录制映射 in -> out & 4K补丁状态）")
        print("  [3] 双向无损卸载（立即还原 0x11C774A20 & 0x11F0ED7F8 原厂指令）")
        print("  [4] 重新显示机内切换说明")
        print("  [0] 退出向导（可拔掉 USB 线，保持开机即可继续录 ProRes）")
        ch = input("请选择 [0-4]: ").strip()
        try:
            if ch == "1":
                lvl, _title = prompt_policy()
                run_mode(port, lvl)
                current_level = lvl
                print_usage_tips(current_level)
            elif ch == "2":
                _line("-")
                run_status(port)
                _line("-")
            elif ch == "3":
                ans = input("确认立即还原原厂指令？[y/N]: ").strip().lower()
                if ans in ("y", "yes"):
                    run_uninstall(port)
                    print("已恢复 100% 原厂状态。")
            elif ch == "4":
                print_usage_tips(current_level)
            elif ch == "0":
                print("再见！如需随时恢复原厂，直接关闭相机电源即可。")
                return 0
            else:
                print("请输入 0~4。")
        except Exception as e:
            print(f"[错误] {e}")


def cmd_self_check():
    """Offline verification of wizard imports, policies, dispatcher bytecode, and host enumeration."""
    code = mp.build_dispatcher()
    hook_q = mp.build_hook_qword()
    for _k, level_code, _title, _desc in POLICY_CHOICES:
        assert level_code in mp.LEVEL_PARSE, f"Invalid policy {level_code}"
        lvl = mp.LEVEL_PARSE[level_code]
        ctl = mp.build_ctl_bytes(level=lvl)
        assert len(ctl) == 32
    usb_cnt = len(detect_service_usb())
    com_cnt = len(detect_com_ports())
    print(
        f"QUICK_UNLOCK SELF-CHECK PASS: {len(POLICY_CHOICES)} policies, "
        f"dispatcher={len(code)}B @ 0x{mp.CODE_VA:x} (ctl=0x{mp.CTL_VA:x}), "
        f"hook=0x{hook_q:016x}, host_usb_s9={usb_cnt}, host_com_ports={com_cnt}"
    )
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="LUMIX DC-S9 (FW 0210) 纯原厂裸机一键 ProRes 422 / 422 HQ 交互式解锁向导"
    )
    ap.add_argument("--port", default=None, help="直接指定串口（例如 COM4）")
    ap.add_argument("--mode", default=None, choices=list(mp.LEVEL_PARSE.keys()),
                    help="非交互指定录制策略（如 split-422 / split-hq / split-dual / 422 / hq / off）")
    ap.add_argument("--fhd-only", action="store_true", help="仅解锁 FHD（不打 4K Bank-7 补丁）")
    ap.add_argument("--self-check", action="store_true", help="离线自检脚本依赖、策略与派发器字节码")
    ap.add_argument("--diagnose", action="store_true",
                    help="只做 Windows USB 驱动诊断（检查 04DA:2370 是否绑定 WinUSB），不连接相机")
    args = ap.parse_args()

    if args.self_check:
        return cmd_self_check()

    if args.diagnose:
        _banner()
        return mlwindrv.main([])

    _banner()
    try:
        port = wait_for_camera(args.port)
        if not port:
            return 0

        if args.mode:
            level_code = args.mode
            res_mask = mp.FHD_ONLY_RES_MASK if args.fhd_only else mp.DEFAULT_RES_MASK
            enable_4k = not args.fhd_only
        else:
            level_code, _title = prompt_policy()
            res_mask, enable_4k = prompt_res_scope(default_fhd_only=args.fhd_only)

        _line("-")
        run_install(port, level_code, res_mask, enable_4k)
        print_usage_tips(level_code)

        if args.mode:
            return 0
        return interactive_session(port, level_code)
    except KeyboardInterrupt:
        print("\n已由用户中断。")
        return 130
    except Exception as e:
        print(f"\n[运行错误] {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
