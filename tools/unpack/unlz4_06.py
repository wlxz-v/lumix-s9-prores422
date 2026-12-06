#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""unlz4_06.py -- 解压 Panasonic DC-S9 06_compress_pr.bin（标准 raw LZ4 block）

文件布局（fw/dec/06_compress_pr.bin）：
  +0x000  u32 LE  uncomp_size   0x022742D0 (36,127,440 B) -> RAM 0x11C336000..0x11E5AA2D0
  +0x004  u32 LE  comp_size     0x00DFAB9E (14,658,462 B)
  +0x800  ...     raw LZ4 block (comp_size 字节)

用法：
  python fw/unlz4_06.py [in_path] [out_path]
"""
import os
import struct
import sys
import time


def lz4_decompress_block(src: bytes, expected_size: int) -> bytes:
    """Pure-Python standard raw LZ4 block decompressor."""
    # Try native lz4.block if installed for instant speed; fallback to pure Python
    try:
        import lz4.block
        return lz4.block.decompress(src, uncompressed_size=expected_size)
    except ImportError:
        pass

    out = bytearray(expected_size)
    mv = memoryview(src)
    n = len(src)
    ip = 0
    op = 0

    while ip < n:
        token = src[ip]
        ip += 1

        # 1) Literals
        lit_len = token >> 4
        if lit_len == 15:
            while True:
                b = src[ip]
                ip += 1
                lit_len += b
                if b != 255:
                    break
        if lit_len:
            out[op:op + lit_len] = mv[ip:ip + lit_len]
            ip += lit_len
            op += lit_len

        if ip >= n:
            break

        # 2) Match
        offset = src[ip] | (src[ip + 1] << 8)
        ip += 2
        if offset == 0 or offset > op:
            raise ValueError(f"Invalid LZ4 offset {offset} at ip={ip:#x}, op={op:#x}")

        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while True:
                b = src[ip]
                ip += 1
                match_len += b
                if b != 255:
                    break

        m_pos = op - offset
        if offset >= match_len:
            out[op:op + match_len] = out[m_pos:m_pos + match_len]
            op += match_len
        else:
            # Overlapping RLE-like copy
            rem = match_len
            while rem > 0:
                step = min(offset, rem)
                out[op:op + step] = out[m_pos:m_pos + step]
                op += step
                m_pos += step
                rem -= step

    if op != expected_size:
        raise ValueError(f"Decompressed size {op} != expected {expected_size}")
    return bytes(out)


def main():
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    fw_dir = os.path.join(repo_root, "firmware")
    in_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(fw_dir, "06_compress_pr.bin")
    out_path = sys.argv[2] if len(sys.argv) > 2 else os.path.join(fw_dir, "06_compress_pr.unpacked.bin")

    raw = open(in_path, "rb").read()
    uncomp_size, comp_size = struct.unpack_from("<II", raw, 0)
    stream = raw[0x800:0x800 + comp_size]
    print(f"Input  : {in_path} ({len(raw)} B)")
    print(f"Header : uncomp={uncomp_size} ({uncomp_size:#x}), comp={comp_size} ({comp_size:#x})")

    t0 = time.time()
    data = lz4_decompress_block(stream, uncomp_size)
    dt = time.time() - t0
    with open(out_path, "wb") as f:
        f.write(data)
    print(f"Output : {out_path} ({len(data)} B) in {dt:.2f}s")


if __name__ == "__main__":
    main()
