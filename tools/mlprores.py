#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""mlprores.py - Smart multi-resolution Apple ProRes 422 / 422 HQ RAM hook for LUMIX DC-S9 (FW 0210).

Installs a compact, position-fixed ARM64 dispatcher into unused RAM slack (0x11E5AA400)
and redirects the single real-button AVS_AVD_RecStart call site at 0x11C774A24.
100% RAM-only (zero flash/eMMC writes; power-off restores stock firmware completely).

How it works:
  When the user presses the camera's real red REC button in any stock MOV mode
  (FHD, UHD 4K, C4K, DCI 2K, 5.7K/5.9K, Anamorphic 4K), the dispatcher:
    1. Reads control block at 0x11E5AA600 (level: 0=OFF, 1=ProRes 422, 2=ProRes 422 HQ,
       3=Split 422 [MOV 422/10-L->422, MOV 420/10-L & MP4=stock],
       4=Split HQ  [MOV 422/10-L->HQ,  MOV 420/10-L & MP4=stock],
       5=Split Dual [MOV 420->422, MOV 422->HQ, MP4=stock]).
    2. Looks up incoming rec_param->mode ([x1+0]) in firmware table 0x11E007370 (661 x 60B).
    3. Classifies MOV 422 10-bit (codec==5, prof==2) vs MOV 420 10-bit (codec==8, f1c==2);
       MP4 / MP4 Lite / Proxy / 8-bit modes always pass through unmodified.
    4. Detects exact resolution (res code) + framerate slot (59.94/50/29.97/25/23.98/24p)
       using both table fps fields and rec_param->sys_freq ([x1+0x10]: 0=NTSC, 1=PAL).
    5. Maps 1:1 to the matching-resolution, matching-framerate Apple ProRes 422 or 422 HQ mode.
    6. Records telemetry (last_in_mode, last_out_mode, last_sys_freq, hit_count) in RAM.

Subcommands:
    selftest                        Disassemble & verify ARM64 hook + mapping table offline
    install [--level split-422|split-hq|split-dual|422|hq|off] [--force HEX] [--port COMx]
                                    Install smart hook into live DC-S9 RAM via COMx
    mode <off|422|hq|split-422|split-hq|split-dual> [--force HEX] [--port COMx]
                                    Switch ProRes level live without reinstalling hook
    status [--port COMx]            Read live control block & telemetry from DC-S9
    uninstall [--port COMx]         Restore stock instruction at 0x11C774A24
"""
import argparse
import os
import struct
import sys
import time

# ---- Locate unpacked firmware partitions (standalone + sibling magiclumix fallback) ----
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_FW_DIR = os.path.join(_REPO_ROOT, "firmware")
_P06_NAMES = (
    "06_compress_pr.unpacked.bin",
    "06_compress_pr_unpacked.bin",
    "分区06_压缩主程序LZ4解压_compress_pr_unpacked.bin",
)
_P09_NAMES = (
    "09_postboot3_r.bin",
    "分区09_启动后3副本_postboot3_r.bin",
)
_P06_EXPECTED_SIZE = 36127440
_P09_EXPECTED_SIZE = 8257536


def _candidate_fw_dirs():
    """Return ordered list of directories that may contain unpacked DC-S9 FW 0210 partitions."""
    dirs = []
    env_dir = os.environ.get("LUMIX_FW_DIR")
    if env_dir:
        dirs.append(env_dir)
    dirs.extend([
        _FW_DIR,
        os.path.join(_REPO_ROOT, "20_固件数据_FIRMWARE"),
        os.path.join(_REPO_ROOT, "fw", "dec"),
        os.path.join(os.path.dirname(_REPO_ROOT), "magiclumix", "20_固件数据_FIRMWARE"),
    ])
    return [d for d in dirs if d and os.path.isdir(d)]


def _find_partition06():
    """Return the path of the unpacked 06_compress_pr image (36,127,440 B), or None if absent."""
    for d in _candidate_fw_dirs():
        for name in _P06_NAMES:
            cand = os.path.join(d, name)
            if os.path.isfile(cand):
                return cand
        for f in sorted(os.listdir(d)):
            if "compress_pr" in f and "unpacked" in f and f.endswith(".bin"):
                cand = os.path.join(d, f)
                if os.path.getsize(cand) == _P06_EXPECTED_SIZE:
                    return cand
    return None


# ---- Verified DC-S9 FW 0210 addresses ----
HOOK_ADDR = 0x11C774A20         # qword containing 0x11C774A20 + 0x11C774A24
HOOK_SITE = 0x11C774A24         # bl 0x11C76E910
ORIG_QWORD = 0x97FFE7BBF900041F # str xzr, [x0, #8] ; bl 0x11c76e910
ORIG_W0 = 0xF900041F
AVS_RECSTART_WRAP = 0x11C76E910

MODE_TABLE_VA = 0x11E007370
MODE_TABLE_COUNT = 0x295        # 661 entries, stride 0x3C (60 B); file off = MODE_TABLE_VA - 0x11C336000 = 0x1CD1370

CODE_VA = 0x11E5AA400           # Smart dispatcher entry point
CTL_OFFSET = 0x200              # 512 B code window (dispatcher ~472 B -> 40 B headroom)
CTL_VA = CODE_VA + CTL_OFFSET   # 0x11E5AA600: 32-byte live control + telemetry block
CTL_MAGIC = 0x50524F32          # "PRO2"

# Verified 4K/C4K ProRes Bank-7 RAM patch (Preset4 @ 0x11F0ED7D0 in 09_postboot3_r):
#   0x11F0ED7F8: mov  w1, #0x40c00000  (0x52A81801)
#   0x11F0ED7FC: csel w1, w1, w0, eq   (0x1A800021) -> nop (0xD503201F)
# Keeps 1,036 MB Bank-7 ring + 254 MB 0xC0 instead of 3.004 GB Bank-0x41 OOM.
PRORES4K_QADDR = 0x11F0ED7F8
PRORES4K_ORIG_QWORD = 0x1A80002152A81801
PRORES4K_NOP_QWORD = 0xD503201F52A81801
_P09_BASE = 0x11ECF6000
_P09_NAME = "分区09_启动后3副本_postboot3_r.bin"

# Verified default on real DC-S9 FW 0210 (2026-12-05):
#   res=12 (FHD 1920x1080: 422 121-126M & 50p HQ 378M),
#   res=11 (UHD 4K 3840x2160: 25p 422 553M),
#   res=7  (C4K 4096x2160: 25p 422 541M & 25p HQ 811M).
FHD_ONLY_RES_MASK = (1 << 12)                                   # 0x00001000
DEFAULT_RES_MASK = (1 << 12) | (1 << 11) | (1 << 7)             # 0x00001880 (FHD + UHD 4K + C4K)
ALL_RES_MASK = 0xFFFFFFFF

# Resolution mapping rows: (res_id, min_slot, base_422, base_hq, label)
# Slots: 0=59.94p, 1=50p, 2=29.97p, 3=25p, 4=23.98p, 5=24p
RES_MAP = [
    (12, 0, 0x40D, 0x407, "FHD 1920x1080"),
    (11, 0, 0x3F5, 0x3EF, "UHD 4K 3840x2160"),
    (7,  0, 0x3DD, 0x3D7, "C4K 4096x2160"),
    (23, 0, 0x401, 0x3FB, "DCI 2K 2048x1080"),
    (9,  1, 0x46B, 0x466, "Anamorphic 4K"),
    (22, 2, 0x3B7, 0x3B3, "5.7K/5.9K"),
]

LEVEL_NAMES = {
    0: "OFF (stock)",
    1: "ProRes 422 (all MOV 10-bit; MP4 = stock)",
    2: "ProRes 422 HQ (all MOV 10-bit; MP4 = stock)",
    3: "Split 422: MOV 422/10-L -> ProRes 422 (MOV 420 & MP4 = stock)",
    4: "Split HQ: MOV 422/10-L -> ProRes 422 HQ (MOV 420 & MP4 = stock)",
    5: "Split Dual: MOV 420 -> ProRes 422, MOV 422 -> ProRes 422 HQ (MP4 = stock)",
}
LEVEL_PARSE = {
    "off": 0, "0": 0,
    "422": 1, "1": 1,
    "hq": 2, "422hq": 2, "2": 2,
    "split-422": 3, "split422": 3, "3": 3,
    "split-hq": 4, "splithq": 4, "4": 4,
    "split-dual": 5, "dual": 5, "5": 5,
}


# ---- Mini ARM64 Assembler (uses ONLY caller-saved x9..x15; preserves x0,x1,x2,x30,sp) ----

class Asm64:
    def __init__(self, base_va: int):
        self.base = base_va
        self.words = []
        self.labels = {}
        self.fixups = []

    @property
    def pc(self) -> int:
        return self.base + len(self.words) * 4

    def label(self, name: str):
        self.labels[name] = self.pc

    def emit(self, w: int):
        self.words.append(w & 0xFFFFFFFF)

    def u32(self, v: int):
        self.emit(v)

    def movz(self, rd: int, imm16: int, shift: int = 0, is64: bool = False):
        hw = shift // 16
        sf = 1 if is64 else 0
        self.emit((sf << 31) | 0x52800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rd)

    def movk(self, rd: int, imm16: int, shift: int = 0, is64: bool = False):
        hw = shift // 16
        sf = 1 if is64 else 0
        self.emit((sf << 31) | 0x72800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | rd)

    def mov_imm64(self, rd: int, val: int):
        self.movz(rd, val & 0xFFFF, 0, True)
        for sh in (16, 32, 48):
            chunk = (val >> sh) & 0xFFFF
            if chunk:
                self.movk(rd, chunk, sh, True)

    def ldr_u32(self, rt: int, rn: int, off: int = 0):
        assert off % 4 == 0
        self.emit(0xB9400000 | ((off // 4) << 10) | (rn << 5) | rt)

    def str_u32(self, rt: int, rn: int, off: int = 0):
        assert off % 4 == 0
        self.emit(0xB9000000 | ((off // 4) << 10) | (rn << 5) | rt)

    def ldrh(self, rt: int, rn: int, off: int = 0):
        assert off % 2 == 0
        self.emit(0x79400000 | ((off // 2) << 10) | (rn << 5) | rt)

    def ldrb(self, rt: int, rn: int, off: int = 0):
        self.emit(0x39400000 | (off << 10) | (rn << 5) | rt)

    def add_imm(self, rd: int, rn: int, imm12: int, is64: bool = False):
        sf = 1 if is64 else 0
        self.emit((sf << 31) | 0x11000000 | ((imm12 & 0xFFF) << 10) | (rn << 5) | rd)

    def sub_imm(self, rd: int, rn: int, imm12: int, is64: bool = False):
        sf = 1 if is64 else 0
        self.emit((sf << 31) | 0x51000000 | ((imm12 & 0xFFF) << 10) | (rn << 5) | rd)

    def add_reg(self, rd: int, rn: int, rm: int, is64: bool = False):
        sf = 1 if is64 else 0
        self.emit((sf << 31) | 0x0B000000 | (rm << 16) | (rn << 5) | rd)

    def sub_reg(self, rd: int, rn: int, rm: int, is64: bool = False):
        sf = 1 if is64 else 0
        self.emit((sf << 31) | 0x4B000000 | (rm << 16) | (rn << 5) | rd)

    def lsr_reg(self, rd: int, rn: int, rm: int, is64: bool = False):
        sf = 1 if is64 else 0
        self.emit((sf << 31) | 0x1AC02400 | (rm << 16) | (rn << 5) | rd)

    def cmp_imm(self, rn: int, imm12: int, is64: bool = False):
        sf = 1 if is64 else 0
        self.emit((sf << 31) | 0x7100001F | ((imm12 & 0xFFF) << 10) | (rn << 5))

    def cmp_reg(self, rn: int, rm: int, is64: bool = False):
        sf = 1 if is64 else 0
        self.emit((sf << 31) | 0x6B00001F | (rm << 16) | (rn << 5))

    def cbz(self, rt: int, target: str, is64: bool = False):
        sf = 1 if is64 else 0
        self.fixups.append((len(self.words), "cbz", (sf, rt, 0), target))
        self.emit(0)

    def cbnz(self, rt: int, target: str, is64: bool = False):
        sf = 1 if is64 else 0
        self.fixups.append((len(self.words), "cbz", (sf, rt, 1), target))
        self.emit(0)

    def tbz(self, rt: int, bit: int, target: str):
        self.fixups.append((len(self.words), "tbz", (rt, bit, 0), target))
        self.emit(0)

    def b_cond(self, cond: int, target: str):
        self.fixups.append((len(self.words), "bcond", cond, target))
        self.emit(0)

    def b(self, target):
        if isinstance(target, int):
            diff = target - self.pc
            assert diff % 4 == 0
            self.emit(0x14000000 | ((diff // 4) & 0x03FFFFFF))
        else:
            self.fixups.append((len(self.words), "b", None, target))
            self.emit(0)

    def dc_cvac(self, rt: int):
        self.emit(0xD50B7A20 | rt)

    def dsb_sy(self):
        self.emit(0xD5033F9F)

    def stp_pre(self, rt1: int, rt2: int, rn: int, imm_bytes: int):
        assert imm_bytes % 8 == 0
        imm7 = (imm_bytes // 8) & 0x7F
        self.emit(0xA9800000 | (imm7 << 15) | (rt2 << 10) | (rn << 5) | rt1)

    def ldp_post(self, rt1: int, rt2: int, rn: int, imm_bytes: int):
        assert imm_bytes % 8 == 0
        imm7 = (imm_bytes // 8) & 0x7F
        self.emit(0xA8C00000 | (imm7 << 15) | (rt2 << 10) | (rn << 5) | rt1)

    def stp_off(self, rt1: int, rt2: int, rn: int, imm_bytes: int):
        assert imm_bytes % 8 == 0
        imm7 = (imm_bytes // 8) & 0x7F
        self.emit(0xA9000000 | (imm7 << 15) | (rt2 << 10) | (rn << 5) | rt1)

    def ldp_off(self, rt1: int, rt2: int, rn: int, imm_bytes: int):
        assert imm_bytes % 8 == 0
        imm7 = (imm_bytes // 8) & 0x7F
        self.emit(0xA9400000 | (imm7 << 15) | (rt2 << 10) | (rn << 5) | rt1)

    def ldr_u64(self, rt: int, rn: int, off: int = 0):
        assert off % 8 == 0
        self.emit(0xF9400000 | ((off // 8) << 10) | (rn << 5) | rt)

    def str_u64(self, rt: int, rn: int, off: int = 0):
        assert off % 8 == 0
        self.emit(0xF9000000 | ((off // 8) << 10) | (rn << 5) | rt)

    def blr(self, rn: int):
        self.emit(0xD63F0000 | (rn << 5))

    def ret(self):
        self.emit(0xD65F03C0)

    def mov_reg(self, rd: int, rm: int, is64: bool = False):
        sf = 1 if is64 else 0
        self.emit((sf << 31) | 0x2A0003E0 | (rm << 16) | rd)

    def adr(self, rd: int, target: str):
        self.fixups.append((len(self.words), "adr", rd, target))
        self.emit(0)

    def finish(self) -> bytes:
        for idx, kind, arg, tgt in self.fixups:
            pc = self.base + idx * 4
            dst = self.labels[tgt]
            diff = dst - pc
            assert diff % 4 == 0
            if kind == "b":
                self.words[idx] = 0x14000000 | ((diff // 4) & 0x03FFFFFF)
            elif kind == "bcond":
                imm19 = (diff // 4) & 0x7FFFF
                self.words[idx] = 0x54000000 | (imm19 << 5) | arg
            elif kind == "cbz":
                sf, rt, nz = arg
                imm19 = (diff // 4) & 0x7FFFF
                self.words[idx] = (sf << 31) | (0x34 << 24) | (nz << 24) | (imm19 << 5) | rt
            elif kind == "tbz":
                rt, bit, nz = arg
                imm14 = (diff // 4) & 0x3FFF
                b5 = (bit >> 5) & 1
                b40 = bit & 0x1F
                self.words[idx] = (b5 << 31) | (0x36 << 24) | (nz << 24) | (b40 << 19) | (imm14 << 5) | rt
            elif kind == "adr":
                immlo = diff & 3
                immhi = (diff >> 2) & 0x7FFFF
                self.words[idx] = (immlo << 29) | 0x10000000 | (immhi << 5) | arg
        return struct.pack(f"<{len(self.words)}I", *self.words)


COND_EQ, COND_NE, COND_HS, COND_LO, COND_LS = 0, 1, 2, 3, 9


def build_dispatcher(code_va: int = CODE_VA, ctl_va: int = CTL_VA) -> bytes:
    """Emit the smart ARM64 ProRes dispatcher + embedded resolution map table.

    Input registers (from 0x11C774A24):
      x0 = handle, x1 = rec_param* ([x1+0]=mode, [x1+0x10]=sys_freq), x2 = cb
    Scratch registers used: x9..x15 ONLY.

    Control block level ([ctl_va + 0x04]):
      0 = OFF (stock passthrough)
      1 = Global ProRes 422 (all MOV 10-bit; MP4/MP4 Lite stay stock)
      2 = Global ProRes 422 HQ (all MOV 10-bit; MP4/MP4 Lite stay stock)
      3 = Split 422 (MOV 422/10-L -> ProRes 422; MOV 420/10-L & MP4 = stock)
      4 = Split HQ  (MOV 422/10-L -> ProRes 422 HQ; MOV 420/10-L & MP4 = stock)
      5 = Split Dual (MOV 420/10-L -> ProRes 422; MOV 422/10-L -> ProRes 422 HQ; MP4 = stock)
    """
    a = Asm64(code_va)

    # x9 = CTL_VA
    a.mov_imm64(9, ctl_va)

    # Record telemetry: last_in_mode, last_sys_freq, ++hit_count
    a.ldr_u32(10, 1, 0x00)      # w10 = orig_mode
    a.str_u32(10, 9, 0x10)      # ctl.last_in_mode = orig_mode
    a.ldr_u32(11, 1, 0x10)      # w11 = sys_freq (0=NTSC, 1=PAL, 2=CINEMA)
    a.str_u32(11, 9, 0x18)      # ctl.last_sys_freq = sys_freq
    a.ldr_u32(12, 9, 0x1C)      # w12 = hit_count
    a.add_imm(12, 12, 1)
    a.str_u32(12, 9, 0x1C)

    # Check ctl.level (0 = OFF)
    a.ldr_u32(12, 9, 0x04)      # w12 = level (0..5)
    a.cbz(12, "passthrough")

    # Check ctl.force_mode (non-zero -> direct override)
    a.ldr_u32(13, 9, 0x08)      # w13 = force_mode
    a.cbnz(13, "apply_w13")

    # Scan firmware 60-byte mode table (0x11E007370, 661 entries) for [x13+0] == w10
    a.mov_imm64(13, MODE_TABLE_VA)
    a.movz(14, MODE_TABLE_COUNT)

    a.label("scan_tbl")
    a.ldr_u32(15, 13, 0x00)
    a.cmp_reg(15, 10)
    a.b_cond(COND_EQ, "found_entry")
    a.add_imm(13, 13, 0x3C, is64=True)
    a.sub_imm(14, 14, 1)
    a.cbnz(14, "scan_tbl")
    a.b("passthrough")

    a.label("found_entry")
    # x13 points to 60-byte firmware entry:
    #   +0x04 = codec (5=H.264 4:2:2 10b MOV, 8=HEVC 4:2:0 10b MOV, others=MP4/8b/ProRes)
    #   +0x14 = prof  (2=4:2:2 10b when codec==5)
    #   +0x1C = f1c   (2=LongGOP when codec==8; 0=Proxy)
    # Classify incoming mode into w10: 2=MOV 422 10b, 1=MOV 420 10b, else passthrough
    a.ldr_u32(10, 13, 0x04)     # w10 = codec
    a.ldr_u32(14, 13, 0x14)     # w14 = prof
    a.ldr_u32(15, 13, 0x1C)     # w15 = f1c

    a.cmp_imm(10, 5)
    a.b_cond(COND_NE, "chk_mov420")
    a.cmp_imm(14, 2)
    a.b_cond(COND_NE, "passthrough")
    a.movz(10, 2)               # kind = 2 (MOV 422 10-bit)
    a.b("have_kind")

    a.label("chk_mov420")
    a.cmp_imm(10, 8)
    a.b_cond(COND_NE, "passthrough")
    a.cmp_imm(15, 2)
    a.b_cond(COND_NE, "passthrough")
    a.movz(10, 1)               # kind = 1 (MOV 420 10-bit)

    a.label("have_kind")
    # Resolve (w12=level, w10=kind) -> effective w12 in {1=422, 2=HQ} or passthrough
    a.cmp_imm(12, 2)
    a.b_cond(COND_LS, "mode_decided")   # level 1 or 2 -> keep w12
    a.cmp_imm(12, 3)
    a.b_cond(COND_NE, "chk_lvl4")
    a.cmp_imm(10, 2)
    a.b_cond(COND_NE, "passthrough")    # split-422: only MOV 422/10-L
    a.movz(12, 1)
    a.b("mode_decided")

    a.label("chk_lvl4")
    a.cmp_imm(12, 4)
    a.b_cond(COND_NE, "chk_lvl5")
    a.cmp_imm(10, 2)
    a.b_cond(COND_NE, "passthrough")    # split-hq: only MOV 422/10-L
    a.movz(12, 2)
    a.b("mode_decided")

    a.label("chk_lvl5")
    a.cmp_imm(12, 5)
    a.b_cond(COND_NE, "passthrough")
    a.mov_reg(12, 10)                   # split-dual: kind 1->422, kind 2->HQ

    a.label("mode_decided")
    # Load fps & res from 60-byte firmware entry:
    #   +0x08 = fps_ntsc (w14), +0x0C = fps_pal (w15), +0x20 = res (w10)
    a.ldr_u32(14, 13, 0x08)     # w14 = fps_ntsc
    a.ldr_u32(15, 13, 0x0C)     # w15 = fps_pal
    a.ldr_u32(10, 13, 0x20)     # w10 = res

    # Map (w14=fps_ntsc, w15=fps_pal, w11=sys_freq) -> w14 = slot (0..5)
    #   fps_ntsc == 4 -> 59.94p (slot 0) or PAL 50p (slot 1 if sys_freq==1 && fps_pal==8)
    #   fps_ntsc == 3 -> 29.97p (slot 2) or PAL 25p (slot 3 if sys_freq==1 && fps_pal==7)
    #   fps_ntsc == 0 -> 23.98p (slot 4)
    #   fps_ntsc == 11 -> 24.00p (slot 5)
    a.cmp_imm(14, 4)
    a.b_cond(COND_NE, "chk_30")
    a.movz(14, 0)               # slot = 0 (59.94p)
    a.cmp_imm(11, 1)
    a.b_cond(COND_NE, "have_slot")
    a.cmp_imm(15, 8)
    a.b_cond(COND_NE, "have_slot")
    a.movz(14, 1)               # slot = 1 (50.00p)
    a.b("have_slot")

    a.label("chk_30")
    a.cmp_imm(14, 3)
    a.b_cond(COND_NE, "chk_2398")
    a.movz(14, 2)               # slot = 2 (29.97p)
    a.cmp_imm(11, 1)
    a.b_cond(COND_NE, "have_slot")
    a.cmp_imm(15, 7)
    a.b_cond(COND_NE, "have_slot")
    a.movz(14, 3)               # slot = 3 (25.00p)
    a.b("have_slot")

    a.label("chk_2398")
    a.cmp_imm(14, 0)
    a.b_cond(COND_NE, "chk_24")
    a.movz(14, 4)               # slot = 4 (23.98p)
    a.b("have_slot")

    a.label("chk_24")
    a.cmp_imm(14, 11)
    a.b_cond(COND_NE, "passthrough")
    a.movz(14, 5)               # slot = 5 (24.00p)

    a.label("have_slot")
    # Check res_mask bit: (ctl.res_mask >> res) & 1
    a.ldr_u32(15, 9, 0x0C)      # w15 = res_mask
    a.lsr_reg(15, 15, 10)
    a.tbz(15, 0, "passthrough")

    # Search embedded 8-byte RES_MAP entries: { u8 res, u8 min_slot, u16 base_422, u16 base_hq, u16 pad }
    a.adr(13, "res_table")
    a.movz(15, len(RES_MAP))

    a.label("scan_res")
    a.ldrb(11, 13, 0)           # w11 = row.res
    a.cmp_reg(11, 10)
    a.b_cond(COND_EQ, "found_res")
    a.add_imm(13, 13, 8, is64=True)
    a.sub_imm(15, 15, 1)
    a.cbnz(15, "scan_res")
    a.b("passthrough")

    a.label("found_res")
    a.ldrb(11, 13, 1)           # w11 = min_slot
    a.cmp_reg(14, 11)
    a.b_cond(COND_LO, "passthrough")  # slot < min_slot -> unsupported fps for this res
    a.sub_reg(14, 14, 11)       # w14 = slot - min_slot
    a.cmp_imm(12, 2)            # level == 2 (HQ)?
    a.b_cond(COND_EQ, "pick_hq")
    a.ldrh(13, 13, 2)           # base_422
    a.b("calc_mode")
    a.label("pick_hq")
    a.ldrh(13, 13, 4)           # base_hq
    a.label("calc_mode")
    a.add_reg(13, 13, 14)       # w13 = base + (slot - min_slot)

    a.label("apply_w13")
    a.str_u32(13, 1, 0x00)      # rec_param->mode = new_mode
    a.str_u32(13, 9, 0x14)      # ctl.last_out_mode = new_mode
    a.b(AVS_RECSTART_WRAP)

    a.label("passthrough")
    a.ldr_u32(10, 1, 0x00)
    a.str_u32(10, 9, 0x14)      # ctl.last_out_mode = orig_mode
    a.b(AVS_RECSTART_WRAP)

    # Embedded RES_MAP table (8 bytes per row, 4-byte aligned)
    a.label("res_table")
    for res_id, min_slot, base_422, base_hq, _lbl in RES_MAP:
        w0 = (res_id & 0xFF) | ((min_slot & 0xFF) << 8) | ((base_422 & 0xFFFF) << 16)
        w1 = (base_hq & 0xFFFF)
        a.u32(w0)
        a.u32(w1)

    raw = a.finish()
    # Pad to 8-byte boundary for clean eq writes
    if len(raw) % 8:
        raw += b"\x00" * (8 - len(raw) % 8)
    assert code_va + len(raw) <= ctl_va, f"Code overflow: 0x{code_va+len(raw):x} > 0x{ctl_va:x}"
    return raw


def build_hook_qword(code_va: int = CODE_VA) -> int:
    diff = code_va - HOOK_SITE
    assert diff % 4 == 0
    bl = 0x94000000 | ((diff // 4) & 0x03FFFFFF)
    return (bl << 32) | ORIG_W0


def build_ctl_bytes(level: int = 1, force_mode: int = 0, res_mask: int = DEFAULT_RES_MASK) -> bytes:
    return struct.pack("<8I", CTL_MAGIC, level, force_mode, res_mask, 0, 0, 0, 0)


# ---- Standalone S9C1 Card Payload Builder ----

def build_s9c1_payload(target_code_va: int = 0x11E5AAB00, default_level: int = 3,
                       res_mask: int = DEFAULT_RES_MASK, patch_4k: bool = True) -> bytes:
    """Build position-independent ARM64 S9C1 card payload that installs/toggles the smart ProRes hook.

    Coexists cleanly with fw21-loader.bin (0x11E5AA400..0x11E5AAA80) by installing
    into 0x11E5AAB00 (code) + 0x11E5AAD00 (ctl) by default.
    When patch_4k=True (default), also patches 0x11F0ED7FC (csel -> nop) in RAM so
    UHD 4K (res=11) & C4K (res=7) ProRes allocate Bank-7 1,036 MB instead of 3 GB Bank-0x41 OOM.
    """
    target_ctl_va = target_code_va + CTL_OFFSET
    disp = build_dispatcher(code_va=target_code_va, ctl_va=target_ctl_va)
    hook_q = build_hook_qword(code_va=target_code_va)

    a = Asm64(0)
    # Prologue (preserve x29, x30, x19, x20)
    a.stp_pre(29, 30, 31, -32)
    a.stp_off(19, 20, 31, 16)

    # Copy embedded dispatcher -> target_code_va (8 bytes per iter)
    a.adr(9, "emb_disp")
    a.mov_imm64(10, target_code_va)
    a.movz(11, len(disp) // 8)
    a.label("cp_loop")
    a.ldr_u64(12, 9, 0)
    a.str_u64(12, 10, 0)
    a.dc_cvac(10)
    a.add_imm(9, 9, 8, is64=True)
    a.add_imm(10, 10, 8, is64=True)
    a.sub_imm(11, 11, 1)
    a.cbnz(11, "cp_loop")

    # Initialize or toggle control block at target_ctl_va
    a.mov_imm64(19, target_ctl_va)
    a.ldr_u32(10, 19, 0x00)
    a.movz(11, CTL_MAGIC & 0xFFFF)
    a.movk(11, (CTL_MAGIC >> 16) & 0xFFFF, 16)
    a.cmp_reg(10, 11)
    a.b_cond(COND_EQ, "toggle_lvl")

    # Fresh init: magic, default_level, force=0, res_mask, telemetry=0
    a.str_u32(11, 19, 0x00)
    a.movz(20, default_level)
    a.str_u32(20, 19, 0x04)
    a.movz(12, 0)
    a.str_u32(12, 19, 0x08)
    a.movz(13, res_mask & 0xFFFF)
    if (res_mask >> 16) & 0xFFFF:
        a.movk(13, (res_mask >> 16) & 0xFFFF, 16)
    a.str_u32(13, 19, 0x0C)
    a.str_u64(12, 19, 0x10)
    a.str_u64(12, 19, 0x18)
    a.b("flush_ctl")

    a.label("toggle_lvl")
    a.ldr_u32(20, 19, 0x04)
    # Cycle: 3 (split-422) -> 4 (split-hq) -> 0 (off) -> 3; if on 1/2/5 -> advance to 3/0
    a.cmp_imm(20, 3)
    a.b_cond(COND_EQ, "to_lvl4")
    a.cmp_imm(20, 4)
    a.b_cond(COND_EQ, "to_lvl0")
    a.movz(20, 3)
    a.b("store_lvl")
    a.label("to_lvl4")
    a.movz(20, 4)
    a.b("store_lvl")
    a.label("to_lvl0")
    a.movz(20, 0)
    a.label("store_lvl")
    a.str_u32(20, 19, 0x04)

    a.label("flush_ctl")
    a.dc_cvac(19)
    a.dsb_sy()

    # Patch HOOK_ADDR (0x11C774A20) -> bl target_code_va
    a.mov_imm64(9, HOOK_ADDR)
    a.mov_imm64(10, hook_q)
    a.str_u64(10, 9, 0)
    a.dc_cvac(9)
    a.dsb_sy()

    if patch_4k:
        # Patch Preset4 4K/C4K Bank-7 gate @ 0x11F0ED7F8 (csel -> nop)
        a.mov_imm64(9, PRORES4K_QADDR)
        a.mov_imm64(10, PRORES4K_NOP_QWORD)
        a.str_u64(10, 9, 0)
        a.dc_cvac(9)
        a.dsb_sy()

    # Full I-cache flush: 0x11C339188 (ic iallu; dsb sy; isb; ret)
    a.mov_imm64(8, 0x11C339188)
    a.blr(8)

    # Console print: printf("S9PRORES: active level=%u (0=OFF 1=422 2=HQ)\r\n", w20)
    a.mov_imm64(8, 0x11CA59AB0)
    a.adr(0, "msg_fmt")
    a.mov_reg(1, 20)
    a.blr(8)

    # Return 0
    a.movz(0, 0)
    a.ldp_off(19, 20, 31, 16)
    a.ldp_post(29, 30, 31, 32)
    a.ret()

    # Align embedded dispatcher to 8 bytes
    if len(a.words) % 2:
        a.u32(0xD503201F)
    a.label("emb_disp")
    for w in struct.unpack(f"<{len(disp)//4}I", disp):
        a.u32(w)

    a.label("msg_fmt")
    msg = b"S9PRORES: active level=%u (0=OFF 1=422 2=HQ 3=SPLIT422 4=SPLITHQ 5=DUAL)\r\n\x00"
    while len(msg) % 4:
        msg += b"\x00"
    for w in struct.unpack(f"<{len(msg)//4}I", msg):
        a.u32(w)

    payload = a.finish()
    assert len(payload) <= 0x7E0 and len(payload) % 4 == 0
    return payload


def cmd_build_s9c1(args):
    import mlbin
    base_va = int(args.base, 0)
    lvl = LEVEL_PARSE[args.level.lower()]
    rmask = ALL_RES_MASK if args.all_res else int(args.res_mask, 0)
    p4k = not getattr(args, "no_4k_patch", False)
    payload = build_s9c1_payload(target_code_va=base_va, default_level=lvl, res_mask=rmask, patch_4k=p4k)
    blob = mlbin.build(payload)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "wb") as f:
        f.write(blob)
    print(f"Wrote S9C1 container: {args.out} ({len(blob)} bytes, payload={len(payload)} bytes, fnv=0x{mlbin.fnv1a32(payload):08X}, target=0x{base_va:x}, default={LEVEL_NAMES[lvl]}, res_mask=0x{rmask:08X}, patch_4k={p4k})")


def _find_partition09():
    """Return the path of the 09_postboot3_r image (8,257,536 B), or None if absent."""
    for d in _candidate_fw_dirs():
        for name in _P09_NAMES:
            cand = os.path.join(d, name)
            if os.path.isfile(cand):
                return cand
        for f in sorted(os.listdir(d)):
            if "postboot3_r" in f and f.endswith(".bin"):
                cand = os.path.join(d, f)
                if os.path.getsize(cand) == _P09_EXPECTED_SIZE:
                    return cand
    return None


def cmd_selftest(args):
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    require_fw = getattr(args, "require_fw", False)
    code = build_dispatcher()
    hook_q = build_hook_qword()
    print(f"Smart ProRes dispatcher: {len(code)} bytes @ 0x{CODE_VA:x}..0x{CODE_VA+len(code):x} (ctl @ 0x{CTL_VA:x})")
    print(f"Hook @ 0x{HOOK_ADDR:x}: orig=0x{ORIG_QWORD:016x} -> new=0x{hook_q:016x}")

    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    res_tbl_bytes = b"".join(struct.pack("<II", (r & 0xFF) | ((ms & 0xFF) << 8) | ((b4 & 0xFFFF) << 16), bh & 0xFFFF)
                             for r, ms, b4, bh, _ in RES_MAP)
    code_only_len = code.index(res_tbl_bytes)
    insns = list(md.disasm(code[:code_only_len], CODE_VA))
    assert len(insns) * 4 == code_only_len, f"Decoded {len(insns)*4} != {code_only_len}"
    bad = [i for i in insns if i.mnemonic in ("eor", "eon", "udf", "uabd")]
    assert not bad, f"Unexpected instructions: {bad}"
    print(f"Capstone decoded {len(insns)}/{code_only_len//4} instructions cleanly (0 invalid):")
    for ins in insns:
        print(f"  0x{ins.address:09x}: {ins.mnemonic:8s} {ins.op_str}")

    # Verify hook instruction decodes to exact bl CODE_VA
    h_ins = list(md.disasm(struct.pack("<Q", hook_q), HOOK_ADDR))
    assert len(h_ins) == 2 and h_ins[1].mnemonic == "bl" and f"0x{CODE_VA:x}" in h_ins[1].op_str, h_ins

    # Verify 4K Bank-7 instruction pair offline (even without firmware files)
    orig_4k_ins = list(md.disasm(struct.pack("<Q", PRORES4K_ORIG_QWORD), PRORES4K_QADDR))
    nop_4k_ins = list(md.disasm(struct.pack("<Q", PRORES4K_NOP_QWORD), PRORES4K_QADDR))
    assert len(orig_4k_ins) == 2 and orig_4k_ins[1].mnemonic == "csel", orig_4k_ins
    assert len(nop_4k_ins) == 2 and nop_4k_ins[1].mnemonic == "nop", nop_4k_ins

    # Cross-check EVERY target mode in RES_MAP against the unpacked 06_compress_pr partition.
    fw_path = _find_partition06()
    if fw_path is None:
        if require_fw:
            raise SystemExit("SELFTEST FAILED: 06_compress_pr unpacked image not found (see firmware/README.md)")
        print("\n[SKIP] 06_compress_pr unpacked image not present -> skipped 66-mode firmware table cross-check (see firmware/README.md)")
    else:
        d06 = open(fw_path, "rb").read()
        B06 = 0x11C336000
        fw_modes = {}
        for i in range(MODE_TABLE_COUNT):
            v = struct.unpack_from("<13I", d06, MODE_TABLE_VA - B06 + i * 0x3C)
            fw_modes[v[0]] = v

        slot_expected_fps = {0: (4, 16), 1: (16, 8), 2: (3, 16), 3: (16, 7), 4: (0, 16), 5: (11, 16)}
        verified = 0
        for res_id, min_slot, base_422, base_hq, lbl in RES_MAP:
            for slot in range(min_slot, 6):
                for lvl, base, prof in [(1, base_422, 2), (2, base_hq, 3)]:
                    m = base + (slot - min_slot)
                    assert m in fw_modes, f"Missing mode 0x{m:x}"
                    v = fw_modes[m]
                    assert v[1] == 9, f"Mode 0x{m:x} codec={v[1]} != 9 (ProRes)"
                    assert v[5] == prof, f"Mode 0x{m:x} prof={v[5]} != {prof}"
                    assert v[8] == res_id, f"Mode 0x{m:x} res={v[8]} != {res_id}"
                    assert (v[2], v[3]) == slot_expected_fps[slot], f"Mode 0x{m:x} fps={(v[2],v[3])} != {slot_expected_fps[slot]}"
                    verified += 1
        print(f"\nFIRMWARE TABLE CROSS-CHECK ({os.path.basename(fw_path)}): {verified}/{verified} ProRes 422 & 422 HQ target modes PASS (exact res, fps, codec=9, profile)!")

        # Cross-check Split-Mode input classification predicates on canonical DC-S9 menu modes:
        #   kind=2 (MOV 422 10-bit): codec==5 && prof==2
        #   kind=1 (MOV 420 10-bit): codec==8 && f1c==2
        #   kind=0 (Stock passthrough: MP4 / MP4 Lite / Proxy / 8-bit)
        split_samples = [
            (0x31D, 2, "C4K MOV 422/10-L 59.94/50p"),
            (0x320, 2, "C4K MOV 422/10-L 29.97/25p"),
            (0x323, 1, "C4K MOV 420/10-L 59.94/50p"),
            (0x326, 1, "C4K MOV 420/10-L 29.97/25p"),
            (0x336, 2, "4K  MOV 422/10-L 59.94/50p"),
            (0x339, 2, "4K  MOV 422/10-L 29.97/25p"),
            (0x33C, 1, "4K  MOV 420/10-L 59.94/50p"),
            (0x33F, 1, "4K  MOV 420/10-L 29.97/25p"),
            (0x36B, 2, "FHD MOV 422/10-L 59.94/50p"),
            (0x36F, 2, "FHD MOV 422/10-L 29.97/25p"),
            (0x372, 1, "FHD MOV 420/10-L 59.94/50p"),
            (0x375, 1, "FHD MOV 420/10-L 29.97/25p"),
            (0x38B, 0, "4K  MP4 420/10-L 29.97/25p"),
            (0x273, 0, "4K  MP4 Lite 29.97/25p"),
            (0x06D, 0, "FHD MP4 420/8-L 29.97/25p"),
            (0x474, 0, "FHD MOV Proxy 29.97/25p"),
        ]
        for mode_id, exp_kind, desc in split_samples:
            assert mode_id in fw_modes, f"Missing sample mode 0x{mode_id:x}"
            v = fw_modes[mode_id]
            codec, prof, f1c = v[1], v[5], v[7]
            got_kind = 2 if (codec == 5 and prof == 2) else (1 if (codec == 8 and f1c == 2) else 0)
            assert got_kind == exp_kind, (
                f"Split classification mismatch for {desc} (0x{mode_id:03x}): "
                f"codec={codec} prof={prof} f1c={f1c} -> kind={got_kind} != {exp_kind}"
            )
        print(f"SPLIT-MODE MENU FILTER CROSS-CHECK: {len(split_samples)}/{len(split_samples)} canonical MOV422/MOV420/MP4/Proxy modes PASS!")

    # Cross-check 4K/C4K Bank-7 Preset4 patch against 09_postboot3_r
    p09_path = _find_partition09()
    if p09_path is None:
        if require_fw:
            raise SystemExit("SELFTEST FAILED: 09_postboot3_r image not found (see firmware/README.md)")
        print("[SKIP] 09_postboot3_r image not present -> skipped firmware byte cross-check (Capstone instruction check PASSED)")
    else:
        d09 = open(p09_path, "rb").read()
        p09_q = struct.unpack_from("<Q", d09, PRORES4K_QADDR - _P09_BASE)[0]
        assert p09_q == PRORES4K_ORIG_QWORD, f"09_postboot3_r mismatch @ 0x{PRORES4K_QADDR:x}: 0x{p09_q:016x} != 0x{PRORES4K_ORIG_QWORD:016x}"
        print(f"4K BANK-7 PATCH CROSS-CHECK ({os.path.basename(p09_path)}) @ 0x{PRORES4K_QADDR:x}: "
              f"stock '{orig_4k_ins[1].mnemonic} {orig_4k_ins[1].op_str}' -> '{nop_4k_ins[1].mnemonic}' PASS!")

    # Sanity-check S9C1 payload generation (with and without 4K patch)
    p_4k = build_s9c1_payload(patch_4k=True)
    p_no4k = build_s9c1_payload(patch_4k=False)
    assert len(p_no4k) < len(p_4k) <= 0x7E0, f"Unexpected S9C1 lengths: no4k={len(p_no4k)}, 4k={len(p_4k)}"
    print(f"S9C1 PAYLOAD CHECK: patch_4k=True ({len(p_4k)}B), patch_4k=False ({len(p_no4k)}B) <= 2016B PASS!")
    print("SELFTEST PASS!")


# ---- Live COMx Console Helpers ----

def _open_console(port_arg):
    import mlconsole
    port = port_arg
    if not port:
        ports = mlconsole.list_ports()
        if not ports:
            raise RuntimeError("No COM ports found. Is DC-S9 in console mode (COMx)?")
        port = ports[0][0]
    c = mlconsole.Console(port, 115200, trace=False)
    return c, port


def _cmd(c, text, wait=0.6):
    c.write(text + "\r")
    t0 = time.time()
    out = b""
    while time.time() - t0 < wait:
        ch = c.read(timeout=0.2, idle=0.1)
        if ch:
            out += ch
            if b"\n>" in out or out.endswith(b">"):
                break
    return out.decode("utf-8", "replace")


def _dq_bytes(c, addr: int, nbytes: int) -> bytes:
    import re
    out = bytearray()
    for off in range(0, nbytes, 16):
        resp = _cmd(c, f"dq {addr + off:x}", 0.7)
        m = re.search(r"([0-9A-Fa-f]{16}):\s*([0-9A-Fa-f]{16})\s+([0-9A-Fa-f]{16})", resp)
        if not m:
            raise RuntimeError(f"dq 0x{addr+off:x} failed: {resp!r}")
        q0 = int(m.group(2), 16)
        q1 = int(m.group(3), 16)
        out += struct.pack("<QQ", q0, q1)
    return bytes(out[:nbytes])


def _eq_bytes(c, addr: int, data: bytes):
    assert len(data) % 8 == 0
    for off in range(0, len(data), 8):
        q = struct.unpack_from("<Q", data, off)[0]
        _cmd(c, f"eq {addr + off:x} {q:016x}", 0.6)


def cmd_install(args):
    lvl = LEVEL_PARSE[args.level.lower()]
    force = int(args.force, 0) if args.force else 0
    rmask = ALL_RES_MASK if args.all_res else int(args.res_mask, 0)
    apply_4k = (not getattr(args, "no_4k_patch", False)) and bool((rmask & ~FHD_ONLY_RES_MASK) or force)
    code = build_dispatcher()
    ctl = build_ctl_bytes(level=lvl, force_mode=force, res_mask=rmask)
    hook_q = build_hook_qword()

    c, port = _open_console(args.port)
    try:
        _cmd(c, "", 0.4)
        ver = _cmd(c, "version", 0.8)
        if "DC-S9" not in ver or "0210" not in ver:
            raise RuntimeError(f"Camera identity check failed on {port}: {ver!r}")

        cur_hook = struct.unpack("<Q", _dq_bytes(c, HOOK_ADDR, 8))[0]
        if cur_hook not in (ORIG_QWORD, hook_q):
            print(f"WARNING: 0x{HOOK_ADDR:x} currently holds 0x{cur_hook:016x} (neither stock nor our hook); proceeding carefully.")

        print(f"[{port}] Writing {len(code)}B smart dispatcher -> 0x{CODE_VA:x}...")
        _eq_bytes(c, CODE_VA, code)
        rb_code = _dq_bytes(c, CODE_VA, len(code))
        if rb_code != code:
            raise RuntimeError("Dispatcher RAM readback mismatch!")

        print(f"[{port}] Writing 32B control block -> 0x{CTL_VA:x} (level={LEVEL_NAMES[lvl]}, force=0x{force:x}, res_mask=0x{rmask:08X})...")
        _eq_bytes(c, CTL_VA, ctl)
        rb_ctl = _dq_bytes(c, CTL_VA, len(ctl))
        if rb_ctl != ctl:
            raise RuntimeError("Control block RAM readback mismatch!")

        if apply_4k:
            cur_4k = struct.unpack("<Q", _dq_bytes(c, PRORES4K_QADDR, 8))[0]
            if cur_4k == PRORES4K_NOP_QWORD:
                print(f"[{port}] 4K Bank-7 patch @ 0x{PRORES4K_QADDR:x} already active.")
            elif cur_4k == PRORES4K_ORIG_QWORD:
                print(f"[{port}] Applying 4K/C4K Bank-7 patch @ 0x{PRORES4K_QADDR:x} (csel -> nop)...")
                _eq_bytes(c, PRORES4K_QADDR, struct.pack("<Q", PRORES4K_NOP_QWORD))
                rb_4k = struct.unpack("<Q", _dq_bytes(c, PRORES4K_QADDR, 8))[0]
                if rb_4k != PRORES4K_NOP_QWORD:
                    raise RuntimeError(f"4K patch readback mismatch: 0x{rb_4k:016x} != 0x{PRORES4K_NOP_QWORD:016x}")
            else:
                raise RuntimeError(f"Unexpected qword @ 0x{PRORES4K_QADDR:x}: 0x{cur_4k:016x} (refusing to patch)")

        print(f"[{port}] Patching 0x{HOOK_SITE:x} -> bl 0x{CODE_VA:x}...")
        _eq_bytes(c, HOOK_ADDR, struct.pack("<Q", hook_q))
        rb_hook = struct.unpack("<Q", _dq_bytes(c, HOOK_ADDR, 8))[0]
        if rb_hook != hook_q:
            raise RuntimeError(f"Hook readback mismatch: 0x{rb_hook:016x} != 0x{hook_q:016x}")

        print(f"INSTALLED & VERIFIED! Level={LEVEL_NAMES[lvl]}, force=0x{force:x}, res_mask=0x{rmask:08X}, 4k_patch={'ACTIVE' if apply_4k else 'SKIPPED'} (100% RAM-only, 0 flash writes).")
    finally:
        c.close()


def cmd_mode(args):
    lvl = LEVEL_PARSE[args.level.lower()]
    force = int(args.force, 0) if args.force else 0
    c, port = _open_console(args.port)
    try:
        _cmd(c, "", 0.4)
        cur = struct.unpack("<8I", _dq_bytes(c, CTL_VA, 32))
        if cur[0] != CTL_MAGIC:
            raise RuntimeError("Smart ProRes dispatcher is not installed yet. Run 'install' first.")
        # Update only [0..15] (magic, level, force_mode, res_mask), preserve telemetry
        new_head = struct.pack("<4I", CTL_MAGIC, lvl, force, cur[3])
        _eq_bytes(c, CTL_VA, new_head)
        print(f"[{port}] Switched live mode -> level={LEVEL_NAMES[lvl]}, force=0x{force:x}")
    finally:
        c.close()


def cmd_status(args):
    c, port = _open_console(args.port)
    try:
        _cmd(c, "", 0.4)
        hook_q = struct.unpack("<Q", _dq_bytes(c, HOOK_ADDR, 8))[0]
        p4k_q = struct.unpack("<Q", _dq_bytes(c, PRORES4K_QADDR, 8))[0]
        ctl = struct.unpack("<8I", _dq_bytes(c, CTL_VA, 32))
        rec_m = struct.unpack("<I", _dq_bytes(c, 0x121692DC0, 4))[0]
        rec_rc = struct.unpack_from("<I", _dq_bytes(c, 0x121692BB0, 8), 4)[0]
        p4k_state = ("PATCHED (Bank-7 1036MB)" if p4k_q == PRORES4K_NOP_QWORD
                     else "STOCK (Bank-0x41 3GB OOM)" if p4k_q == PRORES4K_ORIG_QWORD
                     else "OTHER")
        print(f"Port         : {port}")
        print(f"Hook 0x{HOOK_ADDR:x}: 0x{hook_q:016x} ({'STOCK' if hook_q==ORIG_QWORD else 'ACTIVE' if hook_q==build_hook_qword() else 'CUSTOM'})")
        print(f"4K   0x{PRORES4K_QADDR:x}: 0x{p4k_q:016x} ({p4k_state})")
        if ctl[0] == CTL_MAGIC:
            print(f"Level        : {ctl[1]} ({LEVEL_NAMES.get(ctl[1], '?')})")
            print(f"Force mode   : 0x{ctl[2]:03X}")
            print(f"Res mask     : 0x{ctl[3]:08X}")
            print(f"Last REC in  : 0x{ctl[4]:03X}  ->  out: 0x{ctl[5]:03X}  (sys_freq={ctl[6]}, hits={ctl[7]})")
        else:
            print(f"Control block: not initialized (word0=0x{ctl[0]:08x})")
        print(f"AVS RecStart : last_mode=0x{rec_m:03X}, last_rc=0x{rec_rc:08X}")
    finally:
        c.close()


def cmd_uninstall(args):
    c, port = _open_console(args.port)
    try:
        _cmd(c, "", 0.4)
        _eq_bytes(c, HOOK_ADDR, struct.pack("<Q", ORIG_QWORD))
        rb = struct.unpack("<Q", _dq_bytes(c, HOOK_ADDR, 8))[0]
        if rb != ORIG_QWORD:
            raise RuntimeError(f"Uninstall readback mismatch: 0x{rb:016x}")
        print(f"[{port}] Restored stock instruction at 0x{HOOK_ADDR:x} (0x{ORIG_QWORD:016x}).")

        cur_4k = struct.unpack("<Q", _dq_bytes(c, PRORES4K_QADDR, 8))[0]
        if cur_4k == PRORES4K_NOP_QWORD:
            _eq_bytes(c, PRORES4K_QADDR, struct.pack("<Q", PRORES4K_ORIG_QWORD))
            rb_4k = struct.unpack("<Q", _dq_bytes(c, PRORES4K_QADDR, 8))[0]
            if rb_4k != PRORES4K_ORIG_QWORD:
                raise RuntimeError(f"4K patch uninstall readback mismatch: 0x{rb_4k:016x}")
            print(f"[{port}] Restored stock 4K instruction at 0x{PRORES4K_QADDR:x} (0x{PRORES4K_ORIG_QWORD:016x}).")
        elif cur_4k == PRORES4K_ORIG_QWORD:
            print(f"[{port}] 0x{PRORES4K_QADDR:x} already stock.")
        else:
            print(f"[{port}] WARNING: 0x{PRORES4K_QADDR:x} holds unexpected 0x{cur_4k:016x}; left untouched.")
    finally:
        c.close()


def main():
    ap = argparse.ArgumentParser(description="LUMIX DC-S9 Smart ProRes 422 / 422 HQ RAM Hook (FHD + UHD 4K + C4K)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_st0 = sub.add_parser("selftest", help="Offline Capstone disassembly + firmware table & 4K patch cross-check")
    p_st0.add_argument("--require-fw", action="store_true", help="Fail if unpacked firmware partitions 06/09 are absent")

    p_in = sub.add_parser("install", help="Install smart dispatcher + 4K/C4K Bank-7 patch into live DC-S9 RAM")
    p_in.add_argument("--level", default="422", choices=list(LEVEL_PARSE.keys()))
    p_in.add_argument("--force", default=None, help="Optional fixed AVS rec_mode hex (e.g. 0x40a)")
    p_in.add_argument("--res-mask", default=hex(DEFAULT_RES_MASK), help="Enabled res bitmask (default 0x1880 = FHD + UHD 4K + C4K)")
    p_in.add_argument("--all-res", action="store_true", help="Experimental: enable all resolutions (incl. DCI 2K / A4K / 5.7K)")
    p_in.add_argument("--no-4k-patch", action="store_true", help="Skip Preset4 0x11F0ED7FC Bank-7 patch (FHD-only safety)")
    p_in.add_argument("--port", default=None)

    p_m = sub.add_parser("mode", help="Live-switch ProRes level (off/422/hq)")
    p_m.add_argument("level", choices=list(LEVEL_PARSE.keys()))
    p_m.add_argument("--force", default=None)
    p_m.add_argument("--port", default=None)

    p_st = sub.add_parser("status", help="Read live hook, 4K patch & telemetry")
    p_st.add_argument("--port", default=None)

    p_un = sub.add_parser("uninstall", help="Restore stock 0x11C774A24 & 0x11F0ED7F8 instructions")
    p_un.add_argument("--port", default=None)

    p_b = sub.add_parser("build-s9c1", help="Emit standalone S9C1 SD-card ProRes installer/toggler")
    p_b.add_argument("--out", default="payloads/card-S9PRORES-4K.BIN")
    p_b.add_argument("--base", default="0x11E5AAB00", help="Target RAM VA (default 0x11E5AAB00 avoids fw21-loader)")
    p_b.add_argument("--level", default="422", choices=list(LEVEL_PARSE.keys()))
    p_b.add_argument("--res-mask", default=hex(DEFAULT_RES_MASK), help="Enabled res bitmask (default 0x1880 = FHD + UHD 4K + C4K)")
    p_b.add_argument("--all-res", action="store_true", help="Experimental: enable all resolutions")
    p_b.add_argument("--no-4k-patch", action="store_true", help="Skip Preset4 0x11F0ED7FC Bank-7 patch in S9C1 payload")
    p_b.add_argument("--pad", action="store_true", help="Unused (S9C1 requires exact len+16)")

    args = ap.parse_args()
    {
        "selftest": cmd_selftest,
        "install": cmd_install,
        "mode": cmd_mode,
        "status": cmd_status,
        "uninstall": cmd_uninstall,
        "build-s9c1": cmd_build_s9c1,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
