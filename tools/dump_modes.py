#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""dump_modes.py — DC-S9 (FW 0210) 60 字节录制模式表普查工具（离线）

表位置：06_compress_pr.unpacked.bin 文件偏移 0x1CD1370（= VA 0x11E007370 − 0x11C336000），661 项 × 60 字节
运行时 VA：0x11E007370

字段（已由 ProRes 三个模式号交叉验证）
    +0x00 u32 mode       模式号（AVS_AVD_RecStart 的 rec_param->mode）
    +0x08 u32 fps_ntsc   帧率字段 A（NTSC 侧）
    +0x0C u32 fps_pal    帧率字段 B（PAL 侧）
    +0x20 u32 res_id     编码分辨率 id（不是像素尺寸，映射见 docs/13_MODE_TABLE.md）
    +0x2C u32 title_id_a 菜单标题 id
    +0x30 u32 title_id_b
    +0x34 char[3] tag    三字母标签
    +0x38 u8  cls        类标（0x47 'G' / 0x4D 'M' / 0x46 'F' / 0x4E 'N'）

用法
    python tools/dump_modes.py                   # 全部 661 项
    python tools/dump_modes.py --res 0 27      # 按 res id 过滤
    python tools/dump_modes.py --mode 0x450    # 按模式号过滤
    python tools/dump_modes.py --range 0x43c 0x465
    python tools/dump_modes.py --prores        # 只看 ProRes 族（fpsn=16/fpsp=7）
"""

import argparse
import os
import struct

import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mlprores as _mp
DEFAULT = _mp._find_partition06() or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "firmware", "06_compress_pr.unpacked.bin")
T0, ST, N = 0x1CD1370, 60, 661   # = MODE_TABLE_VA 0x11E007370 - base 0x11C336000

# res id -> 说明（由官方录制实测 + 模式表相邻关系归纳）
RES_LABEL = {
    0: "5952x3968  6K 3:2 open gate",
    27: "5952x3136  6K 17:9",
    28: "5888x3312  5.9K 16:9",
    29: "? (5.9K/5.7K 变体族)",
    30: "? (ProRes 56xx 族)",
    25: "? (4xxx 中间族)",
    26: "? (4xxx 中间族)",
    7: "4096x2160  C4K",
    11: "3840x2160  UHD 4K",
    12: "1920x1080  FHD",
    19: "? (ProRes 2K 族)",
    22: "? (5.7K/5.9K ProRes 族)",
    23: "? (DCI 2K 族)",
    24: "? (ProRes 2K 变体)",
    9: "3840x2560 / 1440x1440 族",
}


def load(path):
    with open(path, "rb") as f:
        return f.read()


def entries(d):
    out = []
    for i in range(N):
        o = T0 + i * ST
        if o + ST > len(d):
            break
        mode, = struct.unpack_from("<I", d, o)
        fpsn, = struct.unpack_from("<I", d, o + 0x08)
        fpsp, = struct.unpack_from("<I", d, o + 0x0C)
        res, = struct.unpack_from("<I", d, o + 0x20)
        t1, = struct.unpack_from("<I", d, o + 0x2C)
        t2, = struct.unpack_from("<I", d, o + 0x30)
        tag = d[o + 0x34:o + 0x37].decode("latin-1", "replace")
        cls = d[o + 0x38]
        out.append(dict(idx=i, mode=mode, fpsn=fpsn, fpsp=fpsp, res=res,
                        t1=t1, t2=t2, tag=tag, cls=cls))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default=DEFAULT)
    ap.add_argument("--res", nargs="*", type=lambda s: int(s, 0))
    ap.add_argument("--mode", default=None)
    ap.add_argument("--range", nargs=2, default=None, metavar=("LO", "HI"))
    ap.add_argument("--prores", action="store_true")
    ap.add_argument("--labels", action="store_true", help="打印 res id 映射表后退出")
    args = ap.parse_args()

    if args.labels:
        for k in sorted(RES_LABEL):
            print(f"res {k:>3}  {RES_LABEL[k]}")
        return

    d = load(args.image)
    rows = entries(d)
    lo = hi = None
    if args.range:
        lo, hi = int(args.range[0], 0), int(args.range[1], 0)
    m = int(args.mode, 0) if args.mode else None

    shown = 0
    for r in rows:
        if args.res and r["res"] not in args.res:
            continue
        if m is not None and r["mode"] != m:
            continue
        if lo is not None and not (lo <= r["mode"] <= hi):
            continue
        if args.prores and not (r["fpsn"] == 16 and r["fpsp"] == 7):
            continue
        print(f"idx {r['idx']:3d}  mode {r['mode']:#06x}  res {r['res']:>3}  "
              f"fpsn {r['fpsn']:>2}  fpsp {r['fpsp']:>2}  "
              f"t {r['t1']:#06x}/{r['t2']:#06x}  tag {r['tag']!r}  cls {r['cls']:#04x}")
        shown += 1
    print(f"-- {shown} entries of {len(rows)}")


if __name__ == "__main__":
    main()
