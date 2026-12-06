#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mlprores4k.py — DC-S9 FW 0210 4K/C4K ProRes RAM 工作内存池补丁（100% RAM-only）

静态突破口（2026-12-05 反汇编 09_postboot3_r 坐实）：
  在 Preset4 (0x11F0ED7D0，ProRes 专用内存布局，由 0x11F116880 档位=3 调入) 中：
    0x11f0ed7e4: cmp   w0, #0xc            ; res_id == 12 (FHD)?
    0x11f0ed7e8: ccmp  w0, #0x17, #4, ne   ; res_id == 23 (DCI 2K)?
    0x11f0ed7ec: mov   w0, #-0x3fc00000    ; 4K/C4K -> 0xC0400000 (3,076 MB -> 负数 -> Bank 0x41 -> S9 OOM!)
    0x11f0ed7f8: mov   w1, #0x40c00000     ; FHD/2K -> 0x40C00000 (1,036 MB -> 正数 -> Bank 7 -> 已实测成功!)
    0x11f0ed7fc: csel  w1, w1, w0, eq      ; <--- 唯一分叉指令！

本工具仅把 0x11F0ED7FC 的 `csel w1, w1, w0, eq` 在 RAM 中改为 `nop`（整 qword 8 字节对齐
写入 0x11F0ED7F8，完整保留低 32 位 `mov w1, #0x40c00000`），使 4K UHD (res=11) 与
C4K (res=7) ProRes 改走 DC-S9 物理内存已实证可用的 1,036 MB Bank-7 环缓冲 + 254 MB
`0xC0` 池，不再向 Bank 0x41 申请 3 GB 导致 OOM 自动重启。

零 Flash 写入；断电/重启或 uninstall 瞬间恢复原厂指令。

用法：
  python tools/mlprores4k.py selftest              # 离线 Capstone + 分区09 原厂字节交叉校验
  python tools/mlprores4k.py status [--port COM3]  # 读取 0x11F0ED7F8 当前状态
  python tools/mlprores4k.py install [--port COM3] # RAM 打补丁（需配合 mlprores.py）
  python tools/mlprores4k.py uninstall [--port COM3] # 还原原厂 csel 指令
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mlprores as mp                                   # noqa: E402

PATCH_QADDR = 0x11F0ED7F8       # 8-byte aligned: [mov w1, #0x40c00000 | csel w1, w1, w0, eq]
PATCH_SITE = 0x11F0ED7FC        # upper 32-bit half
ORIG_W0 = 0x52A81801            # mov  w1, #0x40c00000
ORIG_W1 = 0x1A800021            # csel w1, w1, w0, eq
NOP_W1 = 0xD503201F             # nop

ORIG_QWORD = (ORIG_W1 << 32) | ORIG_W0
PATCH_QWORD = (NOP_W1 << 32) | ORIG_W0

P09_BASE = 0x11ECF6000
P09_NAME = "分区09_启动后3副本_postboot3_r.bin"

# Live pool global VAs (read-only inspection)
POOL_GLOBALS = [
    ("RingBuf_db68", 0x12167DB68, 0x12167DB7C),
    ("0x4D_ProRes0", 0x12167DA48, 0x12167DA84),
    ("0xC0_Shared1", 0x12167DAB0, 0x12167DAB8),
    ("0x85_ProResM", 0x12167DB38, 0x12167DB4C),
]


def cmd_selftest(args):
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    require_fw = getattr(args, "require_fw", False)
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)

    # 1. Capstone verify original and patched instructions
    orig_ins = list(md.disasm(struct.pack("<Q", ORIG_QWORD), PATCH_QADDR))
    assert len(orig_ins) == 2
    assert orig_ins[0].mnemonic == "mov" and "#0x40c00000" in orig_ins[0].op_str, orig_ins[0]
    assert orig_ins[1].mnemonic == "csel" and orig_ins[1].op_str == "w1, w1, w0, eq", orig_ins[1]

    pat_ins = list(md.disasm(struct.pack("<Q", PATCH_QWORD), PATCH_QADDR))
    assert len(pat_ins) == 2
    assert pat_ins[0].mnemonic == "mov" and "#0x40c00000" in pat_ins[0].op_str, pat_ins[0]
    assert pat_ins[1].mnemonic == "nop", pat_ins[1]

    print("  ORIG  0x%x: %s %s ; 0x%x: %s %s" % (
        orig_ins[0].address, orig_ins[0].mnemonic, orig_ins[0].op_str,
        orig_ins[1].address, orig_ins[1].mnemonic, orig_ins[1].op_str))
    print("  PATCH 0x%x: %s %s ; 0x%x: %s" % (
        pat_ins[0].address, pat_ins[0].mnemonic, pat_ins[0].op_str,
        pat_ins[1].address, pat_ins[1].mnemonic))

    # 2. Verify original qword against postboot3_r when available
    p09_path = mp._find_partition09()
    if p09_path is None:
        if require_fw:
            raise SystemExit("SELFTEST FAILED: missing 09_postboot3_r.bin (see firmware/README.md)")
        print("  [SKIP] 09_postboot3_r.bin not present -> skipped firmware byte cross-check")
    else:
        with open(p09_path, "rb") as fh:
            fh.seek(PATCH_QADDR - P09_BASE)
            fw_q = struct.unpack("<Q", fh.read(8))[0]
        assert fw_q == ORIG_QWORD, f"postboot3_r mismatch: 0x{fw_q:016x} != 0x{ORIG_QWORD:016x}"
        print("  postboot3_r (%s) cross-check OK: 0x%x == 0x%016x" % (os.path.basename(p09_path), PATCH_QADDR, fw_q))

    print("SELFTEST PASS!")
    return 0


def cmd_install(args):
    c, port = mp._open_console(args.port)
    try:
        mp._cmd(c, "", 0.4)
        ver = mp._cmd(c, "version", 0.8)
        if "DC-S9" not in ver or "0210" not in ver:
            raise RuntimeError(f"Camera identity check failed on {port}: {ver!r}")
        cur_q = struct.unpack("<Q", mp._dq_bytes(c, PATCH_QADDR, 8))[0]
        if cur_q not in (ORIG_QWORD, PATCH_QWORD):
            raise RuntimeError(
                f"0x{PATCH_QADDR:x} holds 0x{cur_q:016x}, expected stock 0x{ORIG_QWORD:016x} - abort")
        if cur_q == PATCH_QWORD:
            print(f"[{port}] 4K ProRes memory patch already active at 0x{PATCH_QADDR:x}.")
            return
        mp._eq_bytes(c, PATCH_QADDR, struct.pack("<Q", PATCH_QWORD))
        rb = struct.unpack("<Q", mp._dq_bytes(c, PATCH_QADDR, 8))[0]
        if rb != PATCH_QWORD:
            raise RuntimeError(f"readback mismatch: 0x{rb:016x}")
        print(f"[{port}] 4K PRORES MEM PATCH INSTALLED: 0x{PATCH_QADDR:x} = 0x{rb:016x} (csel -> nop, 100% RAM-only)")
        print("       4K/C4K ProRes will now use Bank-7 1,036 MB ring + 254 MB 0xC0 instead of 3 GB Bank-0x41.")
    finally:
        c.close()


def cmd_status(args):
    c, port = mp._open_console(args.port)
    try:
        mp._cmd(c, "", 0.4)
        cur_q = struct.unpack("<Q", mp._dq_bytes(c, PATCH_QADDR, 8))[0]
        state = "PATCHED (4K Bank-7)" if cur_q == PATCH_QWORD else (
            "STOCK (4K -> 3GB Bank-0x41)" if cur_q == ORIG_QWORD else "OTHER")
        print(f"[{port}] 0x{PATCH_QADDR:x} = 0x{cur_q:016x}  [{state}]")
        print("  Live ProRes pool globals:")
        for name, va_a, va_s in POOL_GLOBALS:
            addr = struct.unpack("<Q", mp._dq_bytes(c, va_a & ~7, 8))[0]
            q_s = mp._dq_bytes(c, va_s & ~7, 8)
            size = struct.unpack_from("<I", q_s, va_s & 7)[0]
            print(f"    {name:14s} addr=0x{addr:016x}  size=0x{size:08x} ({size / (1024*1024):.1f} MB)")
    finally:
        c.close()


def cmd_uninstall(args):
    c, port = mp._open_console(args.port)
    try:
        mp._cmd(c, "", 0.4)
        mp._eq_bytes(c, PATCH_QADDR, struct.pack("<Q", ORIG_QWORD))
        rb = struct.unpack("<Q", mp._dq_bytes(c, PATCH_QADDR, 8))[0]
        if rb != ORIG_QWORD:
            raise RuntimeError(f"restore failed: 0x{rb:016x}")
        print(f"[{port}] 0x{PATCH_QADDR:x} restored to STOCK 0x{rb:016x}.")
    finally:
        c.close()


def main():
    ap = argparse.ArgumentParser(description="DC-S9 FW0210 4K ProRes Bank-7 RAM memory patch")
    ap.add_argument("cmd", choices=["selftest", "install", "status", "uninstall"])
    ap.add_argument("--port", default=None)
    ap.add_argument("--require-fw", action="store_true", help="Fail selftest if 09_postboot3_r.bin is absent")
    a = ap.parse_args()
    return {
        "selftest": cmd_selftest,
        "install": cmd_install,
        "status": cmd_status,
        "uninstall": cmd_uninstall,
    }[a.cmd](a) or 0


if __name__ == "__main__":
    sys.exit(main())
