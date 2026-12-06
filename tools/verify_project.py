#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_project.py — LUMIX DC-S9 ProRes 422 / 422 HQ 独立项目一键离线校验器

校验内容（纯本地只读，零网络、零相机连接）：
  1. 预编译 S9C1 载荷（payloads/card-S9PRORES-4K.BIN & card-S9PRORES-FHD.BIN）：
     - 文件大小、MD5、SHA-256 与 data/originals_manifest.json 逐项核对
     - 与 mlprores.build_s9c1_payload() + mlbin.build() 重新生成的字节逐字节比对（证明可 100% 从源码复现）
     - 使用 s9pack.selftest() 做 S9C1 容器封装/解包回环校验
  2. 参考数据表 data/prores_modes_table.csv：确认 95 条 ProRes 模式记录完整
  3. 工具自检：mlprores.py selftest / mlprores4k.py selftest / mlbootprobe.py selftest
  4. 可选原厂固件交叉校验（存在 firmware/ 或设置 LUMIX_FW_DIR 环境变量时自动执行；
     传入 --require-fw 时缺失即报错）：
     - 核对 06_compress_pr.unpacked.bin 与 09_postboot3_r.bin 的 SHA-256
     - 核对 6 处关键固件锚点（0x11C774A20 / 0x11F0ED7F8 / 0x11EE73AA8 / 0x11E007370 / 0x11C339188 / 0x11C87EF50）

用法：
  python tools/verify_project.py
  python tools/verify_project.py --require-fw
"""
import argparse
import csv
import hashlib
import json
import os
import struct
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
sys.path.insert(0, TOOLS)

import mlbin          # noqa: E402
import mlmenu_prores  # noqa: E402
import mlprores       # noqa: E402
import s9pack         # noqa: E402


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def md5_file(path: str) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_step(title: str, cmd: list) -> bool:
    print(f"\n[CHECK] {title}")
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != 0:
        print("  FAIL!")
        if proc.stdout:
            print(proc.stdout.strip())
        if proc.stderr:
            print(proc.stderr.strip())
        return False
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    tail = lines[-3:] if len(lines) > 3 else lines
    for ln in tail:
        print("  " + ln)
    print("  OK")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description="LUMIX DC-S9 ProRes 422 / 422 HQ 独立项目离线自检")
    ap.add_argument("--require-fw", action="store_true",
                    help="若未找到解压后的原厂固件分区（06/09）则判定失败")
    args = ap.parse_args()

    manifest_path = os.path.join(ROOT, "data", "originals_manifest.json")
    manifest = json.load(open(manifest_path, "r", encoding="utf-8"))
    failures = 0

    # 1. Prebuilt payloads hash + byte-for-byte reproducibility from source
    print("[CHECK] 1. 预编译 S9C1 载荷哈希与源码逐字节复现")
    payload_files = []
    for entry in manifest["payloads_L2"]:
        full = os.path.join(ROOT, entry["path"])
        payload_files.append(full)
        if not os.path.isfile(full):
            print(f"  FAIL: missing {entry['path']}")
            failures += 1
            continue
        raw = open(full, "rb").read()
        got_sha = sha256_file(full)
        got_md5 = md5_file(full)
        rebuilt_payload = mlprores.build_s9c1_payload(
            target_code_va=int(entry["target_code_va"], 0),
            default_level=entry["default_level"],
            res_mask=int(entry["res_mask"], 0),
            patch_4k=bool(entry["patch_4k"]),
        )
        rebuilt_blob = mlbin.build(rebuilt_payload)
        ok_size = len(raw) == entry["size"]
        ok_sha = got_sha == entry["sha256"]
        ok_md5 = got_md5 == entry["md5"]
        ok_repro = raw == rebuilt_blob
        if ok_size and ok_sha and ok_md5 and ok_repro:
            print(f"  OK  {entry['path']} ({len(raw)} B, fnv={entry['fnv1a32']}, 100% 源码可复现)")
        else:
            print(f"  FAIL {entry['path']} size={ok_size} sha={ok_sha} md5={ok_md5} repro={ok_repro}")
            failures += 1

    if s9pack.selftest(payload_files) != 0:
        failures += 1

    # 1b. Prebuilt S9M1 Q-Menu plugins hash + byte-for-byte reproducibility from source
    print("\n[CHECK] 1b. 预编译 S9M1 Q 键菜单插件哈希与源码逐字节复现")
    s9m1_files = []
    for entry in manifest.get("s9m1_plugins_L2", []):
        paths_to_check = [entry["path"]]
        if entry.get("dist_path"):
            paths_to_check.append(entry["dist_path"])
        rebuilt_blob = mlmenu_prores.build_s9m1_container(
            name=entry["name"],
            mode=entry["mode"],
            target_code_va=int(entry["target_code_va"], 0),
            res_mask=int(entry["res_mask"], 0),
            patch_4k=bool(entry["patch_4k"]),
        )
        for rel in paths_to_check:
            full = os.path.join(ROOT, rel)
            s9m1_files.append(full)
            if not os.path.isfile(full):
                print(f"  FAIL: missing {rel}")
                failures += 1
                continue
            raw = open(full, "rb").read()
            ok_size = len(raw) == entry["size"]
            ok_sha = sha256_file(full) == entry["sha256"]
            ok_md5 = md5_file(full) == entry["md5"]
            ok_repro = raw == rebuilt_blob
            if ok_size and ok_sha and ok_md5 and ok_repro:
                print(f"  OK  {rel} ({len(raw)} B, title={entry['name']!r}, fnv={entry['fnv1a32']}, 100% 源码可复现)")
            else:
                print(f"  FAIL {rel} size={ok_size} sha={ok_sha} md5={ok_md5} repro={ok_repro}")
                failures += 1

    if s9m1_files and s9pack.selftest(s9m1_files) != 0:
        failures += 1

    # 2. CSV mode table check
    print("\n[CHECK] 2. ProRes 模式表数据文件 (data/prores_modes_table.csv)")
    csv_path = os.path.join(ROOT, "data", "prores_modes_table.csv")
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if len(rows) == 95:
        print(f"  OK  95/95 条 ProRes 模式表记录完整")
    else:
        print(f"  FAIL: expected 95 rows, got {len(rows)}")
        failures += 1

    # 3. Tool selftests
    py = sys.executable
    fw_flag = ["--require-fw"] if args.require_fw else []
    for title, cmd in [
        ("3. mlprores.py selftest（ARM64 分流派发器 + 66 档 ProRes + 16 档分流校验 + 4K 补丁 + S9C1）",
         [py, os.path.join("tools", "mlprores.py"), "selftest"] + fw_flag),
        ("4. mlprores4k.py selftest（Preset4 0x11F0ED7F8 Bank-7 单指令补丁）",
         [py, os.path.join("tools", "mlprores4k.py"), "selftest"] + fw_flag),
        ("5. mlbootprobe.py selftest（0x11EE73AA8 编解码器启动探针）",
         [py, os.path.join("tools", "mlbootprobe.py"), "selftest"] + fw_flag),
        ("6. mlmenu_prores.py selftest（S9M1 Q 键菜单插件头规则 + ARM64 反汇编 + S9QL45 ABI）",
         [py, os.path.join("tools", "mlmenu_prores.py"), "selftest"]),
        ("7. quick_unlock.py --self-check（Windows 交互式一键解锁向导离线自检）",
         [py, os.path.join("tools", "quick_unlock.py"), "--self-check"]),
        ("8. build_web.py --check（离线 WebUSB+WebSerial 网页激活器字节码 100% 同步校验）",
         [py, os.path.join("tools", "build_web.py"), "--check"]),
        ("8b. web_server.py --self-check（本机 WinUSB 桥接服务离线自检）",
         [py, os.path.join("tools", "web_server.py"), "--self-check"]),
        ("8c. build_android.py --check（安卓 App S9Config.kt 与 mlprores.py 字节级同步校验）",
         [py, os.path.join("tools", "build_android.py"), "--check"]),
    ]:
        if not run_step(title, cmd):
            failures += 1

    # 4. Firmware partition SHA-256 + 6 anchors check
    print("\n[CHECK] 9. 原厂固件分区 SHA-256 与 6 处关键原厂字节锚点对照")
    p06 = mlprores._find_partition06()
    p09 = mlprores._find_partition09()
    part_paths = {"p06_unpacked": p06, "p09_postboot3": p09}
    part_meta = {item["id"]: item for item in manifest["partitions_L1"]}

    if not p06 or not p09:
        if args.require_fw:
            print(f"  FAIL: missing firmware partitions (p06={p06}, p09={p09})")
            failures += 1
        else:
            print("  [SKIP] 未放置解压后的原厂固件分区（见 firmware/README.md）；跳过原厂二进制逐字节比对")
    else:
        bufs = {}
        for pid, path in part_paths.items():
            meta = part_meta[pid]
            got_sha = sha256_file(path)
            if got_sha == meta["sha256"]:
                print(f"  OK  {pid}: {path} (SHA-256 MATCH)")
                bufs[pid] = open(path, "rb").read()
            else:
                print(f"  FAIL {pid}: SHA-256 mismatch ({got_sha} != {meta['sha256']})")
                failures += 1

        if len(bufs) == 2:
            for anc in manifest["firmware_anchors"]:
                pid = anc["partition"]
                off = int(anc["file_offset"], 16)
                want = int(anc["stock_qword"], 16)
                got = struct.unpack_from("<Q", bufs[pid], off)[0]
                if got == want:
                    print(f"  OK  anchor {anc['name']} @ VA {anc['va']} (off {anc['file_offset']}): 0x{got:016X}")
                else:
                    print(f"  FAIL anchor {anc['name']} @ {anc['va']}: got 0x{got:016X} != want 0x{want:016X}")
                    failures += 1

    print("\n" + "=" * 64)
    if failures == 0:
        print("VERIFY PASS — 所有检查项全部通过！")
        return 0
    print(f"VERIFY FAIL — 共 {failures} 项未通过。")
    return 1


if __name__ == "__main__":
    sys.exit(main())
