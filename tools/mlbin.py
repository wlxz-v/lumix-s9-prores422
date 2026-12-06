#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mlbin.py -- Magic Lumix / DC-S9 "S9C1" 载荷容器工具（自研载荷用）

容器布局（全部小端）::

    +0x00  u32  magic        0x31433953  == "S9C1"  (字节 53 39 43 31)
    +0x04  u32  payloadLen   1..0x7E0，必须 4 字节对齐
    +0x08  u32  fnv1a32      FNV-1a 32 校验（不是 CRC32），对 payload 逐字节
    +0x0C  u32  api          0x210 == 固件 0210，固件版本号字面值
    +0x10  ...  payload      AArch64 机器码，入口就是 payload 第 0 字节

固件侧（fw21-loader.bin）实测校验顺序：
    read(file, buf, 0x800) -> n ; n >= 0x10
    buf[0]   == "S9C1"
    buf[0xC] == 0x210
    len = buf[4] ; 1 <= len <= 0x7E0 ; len % 4 == 0 ; n == len + 0x10
    fnv1a32(buf[0x10 : 0x10+len]) == buf[8]
    -> 打印 "S9L: validation passed"
    -> dc cvau / ic ivau 刷 payload 区间 ; dsb ish ; isb
    -> 打印 "S9L: cache synchronization returned"
    -> blr payload(mode, ctx)      # w0 = 2 或 3, x1 = 上下文指针
    -> 打印 "S9_CARD_LOADER: C returned %d"

用法::

    python mlbin.py info  X.BIN              # 解析容器头/校验
    python mlbin.py verify CARD:\\           # 校验卡上所有 .BIN
    python mlbin.py build --payload p.bin --out card-S9AUTO.BIN
    python mlbin.py demo  --out-dir payloads # 生成两个可上机的最小载荷
"""
import argparse
import glob
import os
import struct
import sys

MAGIC = 0x31433953          # "S9C1"
API_0210 = 0x210
MAX_PAYLOAD = 0x7E0
HDR = 0x10
STATUS_VALIDATED = 0x53394C01   # 0x53394C01 = "S9L" + 0x01，loader 回给上层的"已就绪"字
STATUS_C_OK = 0x53394C03        # "S9L" + 0x03

FMT_ENTER = 0x11CA59AB0     # 固件 printf(fmt, ...)，loader 用它打日志


def fnv1a32(buf, h=0x811C9DC5):
    for b in buf:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def build(payload, api=API_0210):
    payload = bytes(payload)
    if not payload:
        raise ValueError("payload 为空")
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload %d 字节超过上限 %d" % (len(payload), MAX_PAYLOAD))
    if len(payload) % 4:
        raise ValueError("payload 必须 4 字节对齐（当前 %d）" % len(payload))
    return struct.pack("<IIII", MAGIC, len(payload), fnv1a32(payload), api) + payload


def parse(blob):
    out = {"bytes": len(blob), "errors": []}
    if len(blob) < HDR:
        out["errors"].append("短于 0x10 字节头")
        return out
    magic, ln, chk, api = struct.unpack_from("<IIII", blob, 0)
    out.update(magic=magic, magic_ok=(magic == MAGIC), payload_len=ln, fnv=chk, api=api)
    out["payload"] = blob[HDR:]
    out["have"] = len(blob) - HDR
    if magic != MAGIC:
        out["errors"].append("magic %#x != %#x ('S9C1')" % (magic, MAGIC))
    if api != API_0210:
        out["errors"].append("api 字 %#x != %#x（非 0210 固件）" % (api, API_0210))
    if not (1 <= ln <= MAX_PAYLOAD):
        out["errors"].append("payloadLen %d 越界 (1..%d)" % (ln, MAX_PAYLOAD))
    if ln % 4:
        out["errors"].append("payloadLen %d 未 4 字节对齐" % ln)
    if out["have"] != ln:
        out["errors"].append("文件长度 %d != len+0x10 = %d（loader 读入量必须精确相等）"
                             % (len(blob), ln + HDR))
    if ln and ln <= len(blob) - HDR:
        calc = fnv1a32(blob[HDR:HDR + ln])
        out["fnv_calc"] = calc
        if calc != chk:
            out["errors"].append("FNV-1a %#010x != 头里 %#010x" % (calc, chk))
    out["ok"] = not out["errors"]
    return out


# ---------------------------------------------------------------- 手写编码器
# 没有交叉编译器时也能产出合法机器码：只覆盖写载荷需要的几条指令。
def movz64(rd, imm16, hw=0):
    return 0xD2800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | (rd & 31)

def movk64(rd, imm16, hw=0):
    return 0xF2800000 | (hw << 21) | ((imm16 & 0xFFFF) << 5) | (rd & 31)

def mov_addr(rd, addr):
    """movz/movk 三条写出任意 64 位常量（这里是 36 位固件地址）。"""
    return [movz64(rd, addr & 0xFFFF),
            movk64(rd, (addr >> 16) & 0xFFFF, 1),
            movk64(rd, (addr >> 32) & 0xFFFF, 2)]

def adr(rd, off):
    immlo = off & 3
    immhi = (off >> 2) & 0x7FFFF
    return 0x10000000 | (immlo << 29) | (immhi << 5) | (rd & 31)

STP_X29X30_PRE16 = 0xA9BF7BFD
LDP_X29X30_POST16 = 0xA8C17BFD
RET = 0xD65F03C0
DSB_SY = 0xD5033F9F
MOV_W0_0 = 0x52800000

def blr(rn):
    return 0xD63F0000 | ((rn & 31) << 5)


def payload_return0():
    """最小功能载荷：保存帧指针、返回码 0、屏障后恢复并返回。"""
    return struct.pack("<5I", STP_X29X30_PRE16, MOV_W0_0, DSB_SY, LDP_X29X30_POST16, RET)

def payload_hello(text=b"S9L: hello from card\n"):
    """打印一行日志后返回 0（遵循 AAPCS64：x0=fmt，x8=printf，blr x8）。"""
    code = [STP_X29X30_PRE16]
    code += mov_addr(8, FMT_ENTER)          # x8 = printf (0x11CA59AB0)
    # adr x0, <字符串>：先占位，回填
    code.append(0)
    str_off_index = len(code) - 1
    code.append(blr(8))                     # blr x8 -> printf(x0)
    code.append(MOV_W0_0)
    code.append(LDP_X29X30_POST16)
    code.append(RET)
    str_off = len(code) * 4
    code[str_off_index] = adr(0, str_off - str_off_index * 4)
    body = struct.pack("<%dI" % len(code), *code) + bytes(text)
    pad = (-len(body)) % 4
    return body + b"\x00" * pad


def cmd_info(path):
    with open(path, "rb") as f:
        blob = f.read()
    p = parse(blob)
    print("%s: %d 字节" % (os.path.basename(path), len(blob)))
    print("  magic      %#010x %s" % (p["magic"], "S9C1 OK" if p["magic_ok"] else "BAD"))
    print("  payloadLen %d (%#x)" % (p["payload_len"], p["payload_len"]))
    print("  api        %#x" % p["api"])
    print("  fnv(头)    %#010x   fnv(算) %#010x" %
          (p["fnv"], p.get("fnv_calc", 0)))
    if p["errors"]:
        for e in p["errors"]:
            print("  ! " + e)
    print("  -> %s" % ("OK" if p["ok"] else "INVALID"))
    return 0 if p["ok"] else 1


def cmd_verify(card):
    pats = [os.path.join(card, "*.BIN"), os.path.join(card, "*.bin")]
    files = sorted({f for p in pats for f in glob.glob(p)})
    if not files:
        print("卡根没有 .BIN: %s" % card)
        return 1
    bad = 0
    for f in files:
        with open(f, "rb") as fh:
            blob = fh.read()
        p = parse(blob)
        tag = "OK  " if p["ok"] else "BAD "
        print("%s %-26s %6d B  api=%#x len=%d" %
              (tag, os.path.basename(f), len(blob), p["api"], p["payload_len"]))
        if not p["ok"]:
            bad += 1
            for e in p["errors"]:
                print("       " + e)
    print("\n%d 个文件，%d 个不合格" % (len(files), bad))
    return 0 if bad == 0 else 1


def cmd_build(a):
    with open(a.payload, "rb") as f:
        raw = f.read()
    if a.pad:
        raw += b"\x00" * ((-len(raw)) % 4)
    blob = build(raw, a.api)
    with open(a.out, "wb") as f:
        f.write(blob)
    print("写出 %s  %d 字节  payload=%d  fnv=%#010x" %
          (a.out, len(blob), len(raw), fnv1a32(raw)))
    return 0


def cmd_demo(a):
    os.makedirs(a.out_dir, exist_ok=True)
    jobs = [("card-MLHELLO.BIN", payload_hello()),
            ("card-MLRET0.BIN", payload_return0())]
    for name, body in jobs:
        blob = build(body)
        path = os.path.join(a.out_dir, name)
        with open(path, "wb") as f:
            f.write(blob)
        print("%-20s %4d B payload=%d fnv=%#010x" % (name, len(blob), len(body), fnv1a32(body)))
        try:
            from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
            md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
            for ins in md.disasm(body, 0):
                print("      %#04x  %-6s %s" % (ins.address, ins.mnemonic, ins.op_str))
        except ImportError:
            print("      (装 capstone 可反汇编自查)")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Magic Lumix S9C1 载荷容器工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("info", help="解析单个容器")
    p.add_argument("path")
    p.set_defaults(func=lambda a: cmd_info(a.path))

    p = sub.add_parser("verify", help="校验卡上全部 .BIN")
    p.add_argument("card")
    p.set_defaults(func=lambda a: cmd_verify(a.card))

    p = sub.add_parser("build", help="把裸机器码打包成 S9C1 容器")
    p.add_argument("--payload", required=True, help="裸 AArch64 代码文件")
    p.add_argument("--out", required=True)
    p.add_argument("--api", type=lambda s: int(s, 0), default=API_0210)
    p.add_argument("--pad", action="store_true", help="自动补 0 到 4 字节对齐")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("demo", help="生成两个最小可上机载荷")
    p.add_argument("--out-dir", default="payloads")
    p.set_defaults(func=cmd_demo)

    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
