#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""mlmenu_prores.py — DC-S9 (FW 0210) S9M1 Q 键菜单 ProRes 422 / 422 HQ 插件生成器与离线 ABI 验证器

将 Apple ProRes 422 / 422 HQ 智能派发器（FHD + UHD 4K + C4K）与 Preset4 Bank-7 4K 单指令补丁
打包为标准 S9M1 容器插件（默认输出为 S9MENU2.BIN，对应 Q 键菜单免费槽位 2），放进 SD 卡根目录
即可在相机 Q 键菜单中自动出现「PRORES 422 HQ」功能模块，按 SET 直接机内切换，无需连接电脑。

协议依据（完整反汇编 card-S9QL45.BIN 与 card-S9MENU2.BIN 坐实）：
  1. S9M1 64 字节头：
     - magic='S9M1', ver=1, api=0x210, flags=0, mode_tag=0
     - payloadLen = 0x1000 (4,096 B), fileLen = 4,160 B, FNV-1a32 校验（无 SHA-256 限制）
     - status_off = 0x0C00 (8B 对齐, <= len-0x100), run_off = 0x0D00 (8B 对齐, <= len-0x198)
     - name 仅允许大写 ASCII A-Z / 0-9 / 空格 / '-' / '.'（最多 19 字符 + NUL）
  2. 运行期主机↔插件状态机：
     - entry(0, NULL)          -> 初始化 status 块，返回 0x53395201
     - entry(2, ["r", "c"])    -> acre_tsk(0x10F9438F0) 创建工作任务（exinf=status_ptr），
                                  经内核表 0x10FAE4D84 换算 tid 存入 status+0x14，返回 0x53395401
     - entry(2, ["r", "s"])    -> sta_tsk(tid, 0x5339) 启动工作任务，返回 0x53395402
     - worker 任务就绪         -> stlr status+0x08 = 3，轮询 go_flag(status+0x40) / cancel(status+0x44)
     - entry(2, ["r", "g"])    -> 置 go_flag=1，返回 0x53395403
     - worker 执行安装/切换    -> 将 376B ProRes 派发器拷贝至静态 RAM 0x11E5AAB00（主机卸载插件池后仍常驻），
                                  更新控制块 0x11E5AAC80，打钩 0x11C774A20 与 4K Bank-7 补丁 0x11F0ED7F8，
                                  调 0x11C339188 清全 I-cache，打印状态，置 status+0x08=6，调 ext_tsk(0x10F959AC0)
     - entry(1, ["u"])         -> del_tsk(tid) 回收任务，置 status+0x08=8，返回 0x53395500

用法：
  python tools/mlmenu_prores.py selftest
  python tools/mlmenu_prores.py build --out payloads/S9MENU2.BIN
  python tools/mlmenu_prores.py build --mode hq --name "PRORES 422 HQ" --out payloads/S9MENU2-HQ.BIN
  python tools/mlmenu_prores.py build --mode 422 --name "PRORES 422" --out payloads/S9MENU2-422.BIN
  python tools/mlmenu_prores.py build --mode off --name "PRORES OFF" --out payloads/S9MENU2-OFF.BIN
  python tools/mlmenu_prores.py inspect payloads/S9MENU2.BIN
"""
import argparse
import hashlib
import os
import struct
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TOOLS_DIR)
sys.path.insert(0, TOOLS_DIR)

import mlprores as mp   # noqa: E402
import s9pack           # noqa: E402

# ---- Verified DC-S9 FW 0210 RTOS Syscall & Firmware VAs (TIER A, verified in S9MENU2.BIN) ----
VA_GET_TID = 0x10F959CA0        # int32_t get_tid(void)
VA_ACRE_TSK = 0x10F9438F0       # int32_t acre_tsk(const pk_ctsk *pk) -> internal slot idx
VA_TID_TABLE = 0x10FAE4D84      # u32 kernel_tid = *(u32*)(0x10FAE4D84 + idx * 0x18)
VA_REF_TSK = 0x10F959E80        # int32_t ref_tsk(int32_t tid, void *pk_rtsk)
VA_STA_TSK = 0x10F959FE0        # int32_t sta_tsk(int32_t tid, int32_t stacd)
VA_DLY_TSK = 0x10F959F40        # int32_t dly_tsk(uint32_t ms)
VA_EXT_TSK = 0x10F959AC0        # void    ext_tsk(void) (noreturn; task -> TTS_DMT 0x10)
VA_DEL_TSK = 0x10F959940        # int32_t del_tsk(int32_t tid)
VA_ICACHE_ALL = 0x11C339188     # void    ic_iallu_dsb_isb(void)
VA_PRINTF = 0x11CA59AB0         # int     printf(const char *fmt, ...)

# ---- S9M1 Protocol Return Codes (verified in card-S9QL45.BIN) ----
RC_INIT_OK = 0x53395201         # entry(0, NULL)
RC_CMD_C_OK = 0x53395401        # entry(2, ["r", "c"])
RC_CMD_S_OK = 0x53395402        # entry(2, ["r", "s"])
RC_CMD_G_OK = 0x53395403        # entry(2, ["r", "g"])
RC_CMD_X_OK = 0x53395404        # entry(2, ["r", "x"])
RC_UNLOAD_OK = 0x53395500       # entry(1, ["u"])
STATUS_MAGIC = 0x5339544B       # "S9TK"
STA_STACD = 0x5339              # start code expected by S9M1 convention

# ---- S9M1 Payload Memory Layout (total 4,096 B = 0x1000, strictly 4B aligned) ----
PAYLOAD_SIZE = 0x1000           # 4,096 B (exact minimum required by S9QL45.BIN)
STATUS_OFF = 0x0C00             # 256 B status block (8B aligned, <= 0x1000 - 0x100)
RUN_OFF = 0x0D00                # 408 B host handoff block (8B aligned, <= 0x1000 - 0x198)
EXTRA_OFF = 0
EXTRA_LEN = 0

# Static RAM resident location for the 376B ProRes dispatcher (survives S9QL45 pool free!)
DEFAULT_TARGET_VA = 0x11E5AAB00  # avoids fw21-loader (0x11E5AA400..AAA80)

# Allowed characters in S9M1 menu title (verified at S9QL45.BIN 0x00B4C..0x00B98:
# 'A'-'Z', '0'-'9', and bitmask 0x600100000000 = ' '(0x20), '-'(0x2D), '.'(0x2E))
ALLOWED_NAME_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -.")

COND_GE = 0xA
COND_LT = 0xB
COND_GT = 0xC
COND_LE = 0xD


def validate_menu_name(name: str) -> bytes:
    """Validate S9M1 menu title against S9QL45.BIN's exact character-set & length rules."""
    if not name:
        raise ValueError("Menu name must not be empty")
    if len(name) > 19:
        raise ValueError(f"Menu name too long ({len(name)} > 19 chars): {name!r}")
    bad = [ch for ch in name if ch not in ALLOWED_NAME_CHARS]
    if bad:
        raise ValueError(
            f"Menu name {name!r} contains characters rejected by S9QL45.BIN: {bad!r} "
            f"(only A-Z, 0-9, space, '-', '.' are permitted)"
        )
    return name.encode("ascii")


class Asm64Ext(mp.Asm64):
    """Extended mini ARM64 assembler adding atomic acquire/release, stack, and multiply ops."""

    def mov_x(self, rd: int, rm: int):
        # ORR Xd, XZR, Xm
        self.u32(0xAA0003E0 | ((rm & 31) << 16) | (rd & 31))

    def movn_w(self, rd: int, imm16: int):
        self.u32(0x12800000 | ((imm16 & 0xFFFF) << 5) | (rd & 31))

    def mov_neg_w(self, rd: int, signed_neg: int):
        assert signed_neg < 0
        self.movn_w(rd, (~signed_neg) & 0xFFFF)

    def mov_u32(self, rd: int, val: int):
        lo = val & 0xFFFF
        hi = (val >> 16) & 0xFFFF
        self.movz(rd, lo, 0)
        if hi:
            self.movk(rd, hi, 16)

    def sub_sp(self, imm12: int):
        self.u32(0xD10003FF | ((imm12 & 0xFFF) << 10))

    def add_sp(self, imm12: int):
        self.u32(0x910003FF | ((imm12 & 0xFFF) << 10))

    def add_x_sp(self, rd: int, imm12: int):
        self.u32(0x910003E0 | ((imm12 & 0xFFF) << 10) | (rd & 31))

    def str_u64_sp(self, rt: int, off: int):
        assert off % 8 == 0
        self.u32(0xF90003E0 | ((off // 8) << 10) | (rt & 31))

    def ldr_u64_sp(self, rt: int, off: int):
        assert off % 8 == 0
        self.u32(0xF94003E0 | ((off // 8) << 10) | (rt & 31))

    def str_u32_sp(self, rt: int, off: int):
        assert off % 4 == 0
        self.u32(0xB90003E0 | ((off // 4) << 10) | (rt & 31))

    def ldr_u32_sp(self, rt: int, off: int):
        assert off % 4 == 0
        self.u32(0xB94003E0 | ((off // 4) << 10) | (rt & 31))

    def ldar_w(self, rt: int, rn: int):
        self.u32(0x88DFFC00 | ((rn & 31) << 5) | (rt & 31))

    def stlr_w(self, rt: int, rn: int):
        self.u32(0x889FFC00 | ((rn & 31) << 5) | (rt & 31))

    def csel_w(self, rd: int, rn: int, rm: int, cond: int):
        self.u32(0x1A800000 | ((rm & 31) << 16) | ((cond & 15) << 12) | ((rn & 31) << 5) | (rd & 31))

    def umull(self, xd: int, wn: int, wm: int):
        # UMADDL Xd, Wn, Wm, XZR
        self.u32(0x9BA07C00 | ((wm & 31) << 16) | ((wn & 31) << 5) | (xd & 31))

    def ldr_u32_xreg(self, rt: int, rn: int, rm: int):
        # LDR Wt, [Xn, Xm]
        self.u32(0xB8606800 | ((rm & 31) << 16) | ((rn & 31) << 5) | (rt & 31))

    def cmp_w_zero(self, rn: int):
        self.cmp_imm(rn, 0)

    def adr_offset(self, rd: int, byte_offset: int):
        """Emit ADR Xd, <absolute byte_offset from payload base 0>."""
        idx = len(self.words)
        cur_pc = idx * 4
        imm = byte_offset - cur_pc
        assert -(1 << 20) <= imm < (1 << 20), f"ADR offset out of range: {imm}"
        immlo = imm & 0x3
        immhi = (imm >> 2) & 0x7FFFF
        self.u32(0x10000000 | (immlo << 29) | (immhi << 5) | (rd & 31))


def build_s9m1_payload(
    mode: str = "split-cycle",
    target_code_va: int = DEFAULT_TARGET_VA,
    res_mask: int = mp.DEFAULT_RES_MASK,
    patch_4k: bool = True,
) -> bytes:
    """Build position-independent 4,096-byte S9M1 plugin payload for DC-S9 FW 0210.

    Modes:
      - 'split-cycle': 1st launch -> Split 422 (level=3); 2nd -> Split HQ (level=4); 3rd -> OFF (0)
      - 'cycle':       1st launch -> Global 422 (level=1); 2nd -> Global HQ (level=2); 3rd -> OFF (0)
      - 'split-422':   Always Split 422 (MOV 422/10-L -> ProRes 422; MOV 420 & MP4 = stock)
      - 'split-hq':    Always Split HQ  (MOV 422/10-L -> ProRes 422 HQ; MOV 420 & MP4 = stock)
      - 'split-dual':  Always Split Dual (MOV 420 -> 422; MOV 422 -> HQ; MP4 = stock)
      - '422':         Always Global ProRes 422 (level=1)
      - 'hq':          Always Global ProRes 422 HQ (level=2)
      - 'off':         Disables ProRes and restores stock 0x11C774A20 & 0x11F0ED7F8
    """
    valid_modes = ("split-cycle", "cycle", "split-422", "split-hq", "split-dual", "422", "hq", "off")
    if mode not in valid_modes:
        raise ValueError(f"Unsupported mode: {mode!r}")

    target_ctl_va = target_code_va + mp.CTL_OFFSET
    disp = mp.build_dispatcher(code_va=target_code_va, ctl_va=target_ctl_va)
    hook_q = mp.build_hook_qword(code_va=target_code_va)

    a = Asm64Ext(0)

    # =========================================================================
    # s9m1_entry(w0=argc, x1=argv) @ offset 0x0000
    # =========================================================================
    a.sub_sp(0x70)
    a.stp_off(29, 30, 31, 0x50)
    a.stp_off(19, 20, 31, 0x60)
    a.add_x_sp(29, 0x50)

    # x19 = &status_block (payload + STATUS_OFF)
    a.adr_offset(19, STATUS_OFF)

    # argc == 0 -> init
    a.cbz(0, "cmd_init")

    # argc == 1 -> check "u" (unload)
    a.cmp_imm(0, 1)
    a.b_cond(mp.COND_NE, "chk_argc2")
    a.ldr_u64(9, 1, 0)          # x9 = argv[0]
    a.ldrb(10, 9, 0)
    a.cmp_imm(10, ord("u"))
    a.b_cond(mp.COND_NE, "err_bad_arg")
    a.ldrb(10, 9, 1)
    a.cbnz(10, "err_bad_arg")
    a.b("cmd_unload")

    # argc == 2 -> check argv[0] == "r" and single-char argv[1]
    a.label("chk_argc2")
    a.cmp_imm(0, 2)
    a.b_cond(mp.COND_NE, "err_bad_arg")
    a.ldr_u64(9, 1, 0)          # argv[0]
    a.ldrb(10, 9, 0)
    a.cmp_imm(10, ord("r"))
    a.b_cond(mp.COND_NE, "err_bad_arg")
    a.ldrb(10, 9, 1)
    a.cbnz(10, "err_bad_arg")

    a.ldr_u64(9, 1, 8)          # argv[1]
    a.ldrb(10, 9, 1)
    a.cbnz(10, "err_bad_arg")
    a.ldrb(10, 9, 0)            # w10 = subcommand char

    a.cmp_imm(10, ord("c"))
    a.b_cond(mp.COND_EQ, "cmd_c")
    a.cmp_imm(10, ord("s"))
    a.b_cond(mp.COND_EQ, "cmd_s")
    a.cmp_imm(10, ord("g"))
    a.b_cond(mp.COND_EQ, "cmd_g")
    a.cmp_imm(10, ord("x"))
    a.b_cond(mp.COND_EQ, "cmd_x")

    # Unknown subcommand -> -0x3A4
    a.mov_neg_w(0, -0x3A4)
    a.b("epilogue")

    a.label("err_bad_arg")
    a.mov_neg_w(0, -0x3A1)
    a.b("epilogue")

    # ---- cmd_init: argc == 0 ----
    a.label("cmd_init")
    # Zero first 0x100 bytes of status_block (32 qwords)
    a.mov_x(9, 19)
    a.movz(10, 32)
    a.label("init_zero_loop")
    a.str_u64(31, 9, 0)         # str xzr, [x9]
    a.add_imm(9, 9, 8, is64=True)
    a.sub_imm(10, 10, 1)
    a.cbnz(10, "init_zero_loop")

    a.mov_u32(9, STATUS_MAGIC)
    a.str_u32(9, 19, 0x00)      # status.magic = "S9TK"
    a.movz(9, 1)
    a.str_u32(9, 19, 0x04)      # status.ver = 1
    a.str_u32(9, 19, 0xFC)      # status.inited = 1
    a.mov_u32(0, RC_INIT_OK)
    a.b("epilogue")

    # ---- cmd_c: create worker task via acre_tsk ----
    a.label("cmd_c")
    # 1. Query caller task priority: get_tid() -> ref_tsk(tid, sp+0x30)
    a.mov_imm64(8, VA_GET_TID)
    a.blr(8)                    # w0 = current tid
    a.str_u32(0, 19, 0x18)      # save caller tid
    a.str_u64_sp(31, 0x30)      # zero 32-byte rtsk buffer @ sp+0x30..0x4F
    a.str_u64_sp(31, 0x38)
    a.str_u64_sp(31, 0x40)
    a.str_u64_sp(31, 0x48)
    a.add_x_sp(1, 0x30)
    a.mov_imm64(8, VA_REF_TSK)
    a.blr(8)
    # Default priority if ref_tsk failed: 0x70; else min(rtsk+0x08, 0xEF) + 0x10
    a.movz(9, 0x70)
    a.cbnz(0, "have_pri")
    a.ldr_u32_sp(9, 0x38)       # rtsk.tskpri @ sp+0x38
    a.movz(10, 0xEF)
    a.cmp_imm(9, 0xEF)
    a.csel_w(9, 9, 10, COND_LT)
    a.add_imm(9, 9, 0x10)
    a.label("have_pri")

    # 2. Build pk_ctsk @ sp+0x00 (40 bytes):
    #    +0x00: tskatr  = 1 (u64)
    #    +0x08: exinf   = status_ptr (x19, u64) -- REQUIRED by S9QL45 ref_tsk check!
    #    +0x10: task    = worker_entry (u64)
    #    +0x18: itskpri = w9 (u32)
    #    +0x1C: stksz   = 0x10000 (u32, 64 KiB)
    #    +0x20: 0 (u64)
    a.movz(10, 1)
    a.str_u64_sp(10, 0x00)
    a.str_u64_sp(19, 0x08)
    a.adr(10, "worker_entry")
    a.str_u64_sp(10, 0x10)
    a.str_u32_sp(9, 0x18)
    a.movz(10, 1, 16)           # 0x10000 (64 KiB)
    a.str_u32_sp(10, 0x1C)
    a.str_u64_sp(31, 0x20)

    # 3. Call acre_tsk(&pk_ctsk)
    a.add_x_sp(0, 0x00)
    a.mov_imm64(8, VA_ACRE_TSK)
    a.blr(8)
    a.cmp_w_zero(0)
    a.b_cond(COND_GT, "acre_ok")
    a.str_u32(0, 19, 0x0C)      # status.err = w0
    a.b("epilogue")

    a.label("acre_ok")
    # Translate internal handle w0 -> kernel tskid via *(u32*)(0x10FAE4D84 + w0 * 0x18)
    a.movz(9, 0x18)
    a.umull(9, 0, 9)            # x9 = (u64)w0 * 0x18
    a.mov_imm64(10, VA_TID_TABLE)
    a.ldr_u32_xreg(20, 10, 9)   # w20 = kernel tskid
    a.str_u32(20, 19, 0x14)     # status.tid = kernel tskid (read by S9QL45 @ 0x02F78)

    # Clear go_flag (status+0x40) & cancel_flag (status+0x44)
    a.add_imm(9, 19, 0x40, is64=True)
    a.stlr_w(31, 9)
    a.add_imm(9, 19, 0x44, is64=True)
    a.stlr_w(31, 9)

    # status.state = 1 (created)
    a.add_imm(9, 19, 0x08, is64=True)
    a.movz(10, 1)
    a.stlr_w(10, 9)
    a.mov_u32(0, RC_CMD_C_OK)
    a.b("epilogue")

    # ---- cmd_s: start worker task via sta_tsk(tid, 0x5339) ----
    a.label("cmd_s")
    a.ldr_u32(20, 19, 0x14)     # w20 = tid
    a.cbz(20, "err_s_state")
    a.add_imm(9, 19, 0x08, is64=True)
    a.ldar_w(10, 9)
    a.cmp_imm(10, 1)
    a.b_cond(mp.COND_NE, "err_s_state")
    a.movz(10, 2)
    a.stlr_w(10, 9)             # status.state = 2 (starting)
    a.mov_reg(0, 20)            # w0 = tid
    a.movz(1, STA_STACD)        # w1 = 0x5339
    a.mov_imm64(8, VA_STA_TSK)
    a.blr(8)
    a.cbz(0, "sta_ok")
    a.str_u32(0, 19, 0x0C)
    a.b("epilogue")
    a.label("sta_ok")
    a.mov_u32(0, RC_CMD_S_OK)
    a.b("epilogue")
    a.label("err_s_state")
    a.mov_neg_w(0, -0x3A2)
    a.b("epilogue")

    # ---- cmd_g: signal worker go_flag = 1 ----
    a.label("cmd_g")
    a.add_imm(9, 19, 0x08, is64=True)
    a.ldar_w(10, 9)
    a.cmp_imm(10, 3)
    a.b_cond(mp.COND_NE, "err_g_state")
    a.add_imm(9, 19, 0x40, is64=True)
    a.movz(10, 1)
    a.stlr_w(10, 9)             # go_flag = 1
    a.mov_u32(0, RC_CMD_G_OK)
    a.b("epilogue")
    a.label("err_g_state")
    a.mov_neg_w(0, -0x3A3)
    a.b("epilogue")

    # ---- cmd_x: signal worker cancel_flag = 1 ----
    a.label("cmd_x")
    a.add_imm(9, 19, 0x44, is64=True)
    a.movz(10, 1)
    a.stlr_w(10, 9)             # cancel_flag = 1
    a.mov_u32(0, RC_CMD_X_OK)
    a.b("epilogue")

    # ---- cmd_unload: delete dormant task & return 0x53395500 ----
    a.label("cmd_unload")
    a.ldr_u32(0, 19, 0x14)      # w0 = tid
    a.cbz(0, "unload_done")
    a.mov_imm64(8, VA_DEL_TSK)
    a.blr(8)
    a.str_u32(31, 19, 0x14)     # clear tid
    a.label("unload_done")
    a.add_imm(9, 19, 0x08, is64=True)
    a.movz(10, 8)
    a.stlr_w(10, 9)             # status.state = 8 (unloaded)
    a.mov_u32(0, RC_UNLOAD_OK)

    a.label("epilogue")
    a.ldp_off(19, 20, 31, 0x60)
    a.ldp_off(29, 30, 31, 0x50)
    a.add_sp(0x70)
    a.ret()

    # =========================================================================
    # worker_entry(w0=stacd, x1=exinf)
    # Runs inside the RTOS task created by 'c' and started by 's'.
    # Installs / toggles our ProRes 422 / 422 HQ RAM dispatcher + 4K Bank-7 patch,
    # then calls ext_tsk() so S9QL45 sees TTS_DMT (0x10) and returns cleanly to camera.
    # =========================================================================
    a.label("worker_entry")
    a.sub_sp(0x40)
    a.stp_off(29, 30, 31, 0x00)
    a.stp_off(19, 20, 31, 0x10)
    a.stp_off(21, 22, 31, 0x20)

    # x19 = &status_block (PC-relative, identical to exinf)
    a.adr_offset(19, STATUS_OFF)

    # Signal READY: status.state = 3 (S9QL45 polls [status+0x08] == 3)
    a.add_imm(9, 19, 0x08, is64=True)
    a.movz(10, 3)
    a.stlr_w(10, 9)

    # Wait up to 250 * 20ms = 5s for go_flag (status+0x40) or cancel_flag (status+0x44)
    a.add_imm(21, 19, 0x40, is64=True)   # &go_flag
    a.add_imm(22, 19, 0x44, is64=True)   # &cancel_flag
    a.movz(20, 250)

    a.label("wait_go")
    a.ldar_w(9, 21)
    a.cbnz(9, "do_prores_work")
    a.ldar_w(9, 22)
    a.cbnz(9, "worker_done")
    a.movz(0, 20)               # 20 ms
    a.mov_imm64(8, VA_DLY_TSK)
    a.blr(8)
    a.sub_imm(20, 20, 1)
    a.cbnz(20, "wait_go")
    a.b("worker_done")

    a.label("do_prores_work")
    # Re-check cancel_flag
    a.ldar_w(9, 22)
    a.cbnz(9, "worker_done")

    # status.state = 4 (working)
    a.add_imm(9, 19, 0x08, is64=True)
    a.movz(10, 4)
    a.stlr_w(10, 9)

    if mode == "off":
        # Dedicated OFF module: restore stock AVS_AVD_RecStart & Preset4 Bank-7 instructions
        a.mov_imm64(9, mp.HOOK_ADDR)
        a.mov_imm64(10, mp.ORIG_QWORD)
        a.str_u64(10, 9, 0)
        a.dc_cvac(9)
        a.dsb_sy()

        a.mov_imm64(9, mp.PRORES4K_QADDR)
        a.mov_imm64(10, mp.PRORES4K_ORIG_QWORD)
        a.str_u64(10, 9, 0)
        a.dc_cvac(9)
        a.dsb_sy()

        # Also zero ctl.level if ctl is initialized
        a.mov_imm64(9, target_ctl_va)
        a.ldr_u32(10, 9, 0x00)
        a.mov_u32(11, mp.CTL_MAGIC)
        a.cmp_reg(10, 11)
        a.b_cond(mp.COND_NE, "off_flushed")
        a.str_u32(31, 9, 0x04)
        a.dc_cvac(9)
        a.dsb_sy()
        a.label("off_flushed")
        a.movz(20, 0)
    else:
        # 1. Copy embedded 376B smart ProRes dispatcher -> static RAM target_code_va
        a.adr(9, "emb_disp")
        a.mov_imm64(10, target_code_va)
        a.movz(11, len(disp) // 8)
        a.label("cp_disp")
        a.ldr_u64(12, 9, 0)
        a.str_u64(12, 10, 0)
        a.dc_cvac(10)
        a.add_imm(9, 9, 8, is64=True)
        a.add_imm(10, 10, 8, is64=True)
        a.sub_imm(11, 11, 1)
        a.cbnz(11, "cp_disp")

        # 2. Initialize or update CTL @ target_ctl_va
        a.mov_imm64(21, target_ctl_va)
        a.ldr_u32(10, 21, 0x00)
        a.mov_u32(11, mp.CTL_MAGIC)
        a.cmp_reg(10, 11)
        a.b_cond(mp.COND_EQ, "ctl_exists")

        # Fresh CTL init
        a.str_u32(11, 21, 0x00)             # magic = "PRO2"
        init_map = {
            "split-cycle": 3, "split-422": 3, "split-hq": 4, "split-dual": 5,
            "cycle": 1, "422": 1, "hq": 2,
        }
        init_lvl = init_map[mode]
        a.movz(20, init_lvl)
        a.str_u32(20, 21, 0x04)             # level
        a.str_u32(31, 21, 0x08)             # force_mode = 0
        a.mov_u32(13, res_mask)
        a.str_u32(13, 21, 0x0C)             # res_mask
        a.str_u64(31, 21, 0x10)             # telemetry = 0
        a.str_u64(31, 21, 0x18)
        a.b("ctl_flush")

        a.label("ctl_exists")
        if mode == "cycle":
            # Cycle: 1 (422) -> 2 (HQ) -> 0 (OFF) -> 1 (422)
            a.ldr_u32(20, 21, 0x04)
            a.add_imm(20, 20, 1)
            a.cmp_imm(20, 3)
            a.b_cond(mp.COND_LO, "store_lvl")
            a.movz(20, 0)
            a.label("store_lvl")
            a.str_u32(20, 21, 0x04)
        elif mode == "split-cycle":
            # Split cycle: 3 (Split 422) -> 4 (Split HQ) -> 0 (OFF) -> 3
            a.ldr_u32(20, 21, 0x04)
            a.cmp_imm(20, 3)
            a.b_cond(mp.COND_EQ, "sc_to_4")
            a.cmp_imm(20, 4)
            a.b_cond(mp.COND_EQ, "sc_to_0")
            a.movz(20, 3)
            a.b("store_lvl")
            a.label("sc_to_4")
            a.movz(20, 4)
            a.b("store_lvl")
            a.label("sc_to_0")
            a.movz(20, 0)
            a.label("store_lvl")
            a.str_u32(20, 21, 0x04)
        else:
            fixed_lvl = init_map[mode]
            a.movz(20, fixed_lvl)
            a.str_u32(20, 21, 0x04)
            a.str_u32(31, 21, 0x08)         # clear force_mode
            a.mov_u32(13, res_mask)
            a.str_u32(13, 21, 0x0C)         # refresh res_mask

        a.label("ctl_flush")
        a.dc_cvac(21)
        a.dsb_sy()

        # 3. Patch AVS_AVD_RecStart call site @ 0x11C774A20 -> bl target_code_va
        a.mov_imm64(9, mp.HOOK_ADDR)
        a.mov_imm64(10, hook_q)
        a.str_u64(10, 9, 0)
        a.dc_cvac(9)
        a.dsb_sy()

        # 4. Patch Preset4 4K/C4K Bank-7 gate @ 0x11F0ED7F8 (csel -> nop)
        if patch_4k:
            a.mov_imm64(9, mp.PRORES4K_QADDR)
            a.mov_imm64(10, mp.PRORES4K_NOP_QWORD)
            a.str_u64(10, 9, 0)
            a.dc_cvac(9)
            a.dsb_sy()

    # 5. Full I-cache flush via verified firmware helper 0x11C339188
    a.mov_imm64(8, VA_ICACHE_ALL)
    a.blr(8)

    # 6. Print status to camera console (0x11CA59AB0)
    a.mov_imm64(8, VA_PRINTF)
    a.adr(0, "msg_fmt")
    a.mov_reg(1, 20)
    a.blr(8)

    a.label("worker_done")
    # status.state = 6 (completed cleanly)
    a.add_imm(9, 19, 0x08, is64=True)
    a.movz(10, 6)
    a.stlr_w(10, 9)

    # Terminate worker task cleanly via ext_tsk() -> TTS_DMT (0x10)
    a.mov_imm64(8, VA_EXT_TSK)
    a.blr(8)
    # Fallback return (never reached after ext_tsk)
    a.ldp_off(21, 22, 31, 0x20)
    a.ldp_off(19, 20, 31, 0x10)
    a.ldp_off(29, 30, 31, 0x00)
    a.add_sp(0x40)
    a.ret()

    # ---- Embedded data (8-byte aligned) ----
    if len(a.words) % 2:
        a.u32(0xD503201F)       # nop
    a.label("emb_disp")
    for w in struct.unpack(f"<{len(disp)//4}I", disp):
        a.u32(w)

    a.label("msg_fmt")
    msg = b"S9MENU2 PRORES: level=%u (0=OFF 1=422 2=HQ) [FHD+4K+C4K]\r\n\x00"
    while len(msg) % 4:
        msg += b"\x00"
    for w in struct.unpack(f"<{len(msg)//4}I", msg):
        a.u32(w)

    code_bytes = a.finish()
    if len(code_bytes) > STATUS_OFF:
        raise RuntimeError(f"S9M1 code+data ({len(code_bytes)} B) overlaps status_off (0x{STATUS_OFF:X})")

    # Pad cleanly to exact 4,096 bytes (0x1000)
    return code_bytes + bytes(PAYLOAD_SIZE - len(code_bytes))


def build_s9m1_container(
    name: str = "PRORES 422 HQ",
    mode: str = "cycle",
    target_code_va: int = DEFAULT_TARGET_VA,
    res_mask: int = mp.DEFAULT_RES_MASK,
    patch_4k: bool = True,
) -> bytes:
    """Build complete 4,160-byte S9M1 container passing every S9QL45.BIN rule."""
    validate_menu_name(name)
    payload = build_s9m1_payload(
        mode=mode,
        target_code_va=target_code_va,
        res_mask=res_mask,
        patch_4k=patch_4k,
    )
    hints = struct.pack("<IIII", STATUS_OFF, RUN_OFF, EXTRA_OFF, EXTRA_LEN)
    blob = s9pack.pack_m1(payload, name=name, flags=0, mode_tag=0, hints=hints)
    assert len(blob) == PAYLOAD_SIZE + 0x40
    return blob


def verify_s9m1_blob(blob: bytes, label: str = "S9M1", verbose: bool = False):
    """Run every single header check enforced by S9QL45.BIN (0x00A50..0x00BA0) + Capstone disassembly."""
    assert len(blob) >= 0x40, f"{label}: file too short"
    magic, plen, fnv, ver = struct.unpack_from("<4sIII", blob, 0x00)
    status_off, run_off, extra_off, extra_len = struct.unpack_from("<IIII", blob, 0x10)
    raw_name = blob[0x20:0x34]
    flags, api, mode_tag = struct.unpack_from("<III", blob, 0x34)
    payload = blob[0x40:]

    # S9QL45.BIN exact rules:
    assert magic == b"S9M1", f"{label}: bad magic {magic!r}"
    assert ver == 1, f"{label}: bad ver {ver}"
    assert 0x1000 <= plen <= 0x400000 and plen % 4 == 0, f"{label}: bad payloadLen 0x{plen:X}"
    assert len(blob) == plen + 0x40, f"{label}: fileLen {len(blob)} != {plen + 0x40}"
    assert s9pack.fnv1a32(payload) == fnv, f"{label}: FNV mismatch"
    assert status_off % 8 == 0 and status_off <= plen - 0x100, f"{label}: bad status_off 0x{status_off:X}"
    assert run_off % 8 == 0 and run_off <= plen - 0x198, f"{label}: bad run_off 0x{run_off:X}"
    assert extra_len <= 0x400 and extra_off + extra_len <= plen, f"{label}: bad extra"
    assert flags <= 7 and (flags & 3) != 2 and not (flags >= 4 and (flags & 3) != 1), f"{label}: bad flags {flags}"
    assert api == 0x210, f"{label}: bad api 0x{api:X}"
    assert mode_tag in (0, 0x58503234), f"{label}: bad mode_tag 0x{mode_tag:X}"
    assert b"\x00" in raw_name, f"{label}: name not NUL-terminated"
    name = raw_name.split(b"\x00", 1)[0].decode("ascii")
    validate_menu_name(name)

    # Disassemble all code before embedded dispatcher with Capstone
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    disp = mp.build_dispatcher(code_va=DEFAULT_TARGET_VA, ctl_va=DEFAULT_TARGET_VA + mp.CTL_OFFSET)
    code_end = payload.index(disp) if disp in payload else payload.index(b"S9MENU2 PRORES:")
    insns = list(md.disasm(payload[:code_end], 0))
    assert len(insns) * 4 == code_end, f"{label}: Capstone decoded {len(insns)*4} != {code_end} bytes"
    bad_ops = [i for i in insns if i.mnemonic in ("udf", "eor", "eon")]
    assert not bad_ops, f"{label}: unexpected instructions {bad_ops}"

    # Verify key ABI literals are present in decoded code
    op_dump = "\n".join(f"{i.mnemonic} {i.op_str}" for i in insns)
    for token in ("#0x5201", "#0x5401", "#0x5402", "#0x5403", "#0x5404", "#0x5500", "ldar", "stlr", "umull"):
        assert token in op_dump, f"{label}: missing expected ABI token {token}"

    if verbose:
        print(f"  {label}: name={name!r} size={len(blob)}B code={code_end}B ({len(insns)} insns) fnv=0x{fnv:08X} -> ALL S9QL45 RULES PASS")
    return {
        "name": name,
        "size": len(blob),
        "payload_len": plen,
        "code_bytes": code_end,
        "insns": len(insns),
        "fnv1a32": f"0x{fnv:08X}",
        "sha256": hashlib.sha256(blob).hexdigest(),
        "md5": hashlib.md5(blob).hexdigest(),
    }


def cmd_selftest(_args):
    print("S9M1 ProRes Q-Menu Plugin ABI & Disassembly Selftest:")
    for mode, name in [
        ("split-cycle", "PRORES 422 HQ"),
        ("cycle", "PRORES 422 HQ"),
        ("split-422", "PRORES SPLIT 422"),
        ("split-hq", "PRORES SPLIT HQ"),
        ("split-dual", "PRORES DUAL"),
        ("422", "PRORES 422"),
        ("hq", "PRORES 422 HQ"),
        ("off", "PRORES OFF"),
    ]:
        blob = build_s9m1_container(name=name, mode=mode)
        verify_s9m1_blob(blob, label=f"mode={mode}", verbose=True)

    # Negative test: verify invalid menu name characters (like '/') are rejected
    try:
        validate_menu_name("PRORES 422/HQ")
        raise AssertionError("Should have rejected '/' in S9M1 menu title!")
    except ValueError:
        print("  Negative check OK: rejected '/' in S9M1 title (matches S9QL45.BIN 0x00B4C bitmask)")

    print("SELFTEST PASS!")
    return 0


def cmd_build(args):
    rmask = mp.ALL_RES_MASK if args.all_res else int(args.res_mask, 0)
    base_va = int(args.base, 0)
    patch_4k = not args.no_4k_patch
    blob = build_s9m1_container(
        name=args.name,
        mode=args.mode,
        target_code_va=base_va,
        res_mask=rmask,
        patch_4k=patch_4k,
    )
    info = verify_s9m1_blob(blob, label=os.path.basename(args.out), verbose=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "wb") as f:
        f.write(blob)
    print(f"Wrote S9M1 Q-Menu plugin: {args.out}")
    print(f"  title={info['name']!r}  mode={args.mode}  size={info['size']} B  fnv={info['fnv1a32']}")
    print(f"  sha256={info['sha256']}  md5={info['md5']}")
    return 0


def cmd_inspect(args):
    for path in args.files:
        blob = open(path, "rb").read()
        s9pack.inspect(path)
        info = verify_s9m1_blob(blob, label=os.path.basename(path), verbose=True)
        print(f"  sha256={info['sha256']}")
    return 0


def main():
    ap = argparse.ArgumentParser(description="LUMIX DC-S9 (FW 0210) S9M1 Q-Menu ProRes 422 / 422 HQ Plugin Builder")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("selftest", help="Verify S9M1 header rules, Capstone ARM64 disassembly & S9QL45 ABI")

    pb = sub.add_parser("build", help="Build S9M1 SD-card Q-Menu plugin (.BIN)")
    pb.add_argument("--mode", default="split-cycle",
                    choices=["split-cycle", "cycle", "split-422", "split-hq", "split-dual", "422", "hq", "off"],
                    help="split-cycle=Split422->SplitHQ->OFF (default), cycle=422->HQ->OFF, or fixed split/global/off mode")
    pb.add_argument("--name", default="PRORES 422 HQ",
                    help="Menu title shown in Q-Menu (max 19 chars, A-Z 0-9 space '-' '.')")
    pb.add_argument("--out", default="payloads/S9MENU2.BIN", help="Output S9M1 file path")
    pb.add_argument("--base", default=hex(DEFAULT_TARGET_VA), help="Resident RAM VA for ProRes dispatcher")
    pb.add_argument("--res-mask", default=hex(mp.DEFAULT_RES_MASK),
                    help="Enabled res bitmask (default 0x1880 = FHD + UHD 4K + C4K)")
    pb.add_argument("--all-res", action="store_true", help="Experimental: enable all resolutions in RES_MAP")
    pb.add_argument("--no-4k-patch", action="store_true", help="Skip Preset4 0x11F0ED7FC Bank-7 patch (FHD-only)")

    pi = sub.add_parser("inspect", help="Inspect & validate existing S9M1 ProRes plugin file(s)")
    pi.add_argument("files", nargs="+")

    args = ap.parse_args()
    return {
        "selftest": cmd_selftest,
        "build": cmd_build,
        "inspect": cmd_inspect,
    }[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())
