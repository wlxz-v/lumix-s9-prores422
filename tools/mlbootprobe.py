#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ProRes codec-boot probe (RAM only, 0 flash writes).

Patches a single 4-byte instruction inside VclProResBootManager::doBootActivate
at 0x11EE73AAC (immediately after `bl 0x11EE01980` ProResCodec_Activate at
0x11EE73AA8).  Writes are strictly 8-byte aligned on SITE_QADDR = 0x11EE73AA8,
preserving the low word `bl 0x11EE01980` and never touching 0x11EE73AB0 (FALL).

Our stub records `last_rc` (u32), `hits` (u32), `bootmgr_this` (u64), and
`codec_obj` (u64) into a RAM ring at 0x11E5AD080, then re-executes the original
`cbnz w0, 0x11EE73AEC` branch.

  python tools/mlbootprobe.py selftest
  python tools/mlbootprobe.py install --port COM3
  python tools/mlbootprobe.py status  --port COM3
  python tools/mlbootprobe.py uninstall --port COM3
"""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mlprores as mp                                   # noqa: E402

PROBE_VA = 0x11E5AD000          # stub code (unused RAM slack)
RING_VA = PROBE_VA + 0x80       # 24-byte telemetry: <IIQQ (padded to 32B)

SITE_QADDR = 0x11EE73AA8        # 8-byte aligned qword: [bl 0x11EE01980 | cbnz w0, 0x11EE73AEC]
SITE = 0x11EE73AAC              # upper 32-bit half (return-check of ProResCodec_Activate)
ERR = 0x11EE73AEC               # firmware error path
FALL = SITE + 4                 # 0x11EE73AB0: ldr x0, [x19, #8] (success path)

ORIG_W0 = 0x97FE37B6            # bl   #0x11EE01980
ORIG_WORD = 0x35000200          # cbnz w0, #0x40 (-> 0x11EE73AEC)
ORIG_QWORD = (ORIG_WORD << 32) | ORIG_W0

P09_BASE = 0x11ECF6000          # 分区09_启动后3副本_postboot3_r.bin runtime base VA
P09_NAME = "分区09_启动后3副本_postboot3_r.bin"

RING_LAYOUT = ("last_rc", "hits", "bootmgr_this", "codec_obj")


def build_stub() -> bytes:
    a = mp.Asm64(PROBE_VA)
    a.stp_pre(0, 1, 31, -0x20)          # stp x0,x1,[sp,#-0x20]!
    a.stp_off(2, 3, 31, 0x10)           # stp x2,x3,[sp,#0x10]
    a.mov_imm64(1, RING_VA)             # x1 = ring
    a.str_u32(0, 1, 0)                  # ring+0x00: last_rc (u32) = w0
    a.ldr_u32(2, 1, 4)
    a.add_imm(2, 2, 1)
    a.str_u32(2, 1, 4)                  # ring+0x04: hits (u32)++
    a.str_u64(19, 1, 8)                 # ring+0x08: bootmgr_this (u64) = x19
    a.str_u64(20, 1, 0x10)              # ring+0x10: codec_obj (u64) = x20
    a.dc_cvac(1)                        # clean ring cache line
    a.dsb_sy()
    a.ldp_off(2, 3, 31, 0x10)
    a.ldp_post(0, 1, 31, 0x20)
    a.cbnz(0, "LERR")                   # re-run original branch test
    a.b(FALL)
    a.label("LERR")
    a.b(ERR)
    blob = a.finish()
    while len(blob) % 8:
        blob += b"\x1f\x20\x03\xd5"    # nop padding
    assert PROBE_VA + len(blob) <= RING_VA, "stub overlaps ring"
    return blob


def build_site_qword() -> int:
    diff = PROBE_VA - SITE
    assert diff % 4 == 0
    bword = 0x14000000 | ((diff // 4) & 0x03FFFFFF)
    return (bword << 32) | ORIG_W0


def decode_ring(raw: bytes) -> dict:
    last_rc, hits, bootmgr, codec_obj = struct.unpack_from("<IIQQ", raw, 0)
    return {
        "last_rc": last_rc,
        "hits": hits,
        "bootmgr_this": bootmgr,
        "codec_obj": codec_obj,
    }


def verify_stub(blob: bytes):
    """Decode the stub with capstone so a bad encoding never reaches the camera."""
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    return [
        "%08x  %-7s %s" % (ins.address, ins.mnemonic, ins.op_str)
        for ins in md.disasm(blob, PROBE_VA)
    ]


def arm_on_console(c, port: str, check_identity: bool = True) -> dict:
    """Install and arm the boot probe over an already-open Console handle."""
    blob = build_stub()
    armed_q = build_site_qword()
    mp._cmd(c, "", 0.4)
    if check_identity:
        ver = mp._cmd(c, "version", 0.8)
        if "DC-S9" not in ver or "0210" not in ver:
            raise RuntimeError("camera identity check failed on %s: %r" % (port, ver))

    cur = mp._dq_bytes(c, PROBE_VA, max(len(blob), 0x20))
    is_free = (cur.count(0xFF) == len(cur)) or (cur.count(0x00) == len(cur))
    if cur == blob[:len(cur)]:
        print("[%s] bootprobe stub already present - clearing ring & verifying site" % port)
    elif not is_free:
        raise RuntimeError(
            "probe area 0x%x is not free (first bytes %s). Abort: "
            "refusing to overwrite live firmware RAM."
            % (PROBE_VA, cur[:8].hex()))

    mp._eq_bytes(c, PROBE_VA, blob)
    if mp._dq_bytes(c, PROBE_VA, len(blob)) != blob:
        raise RuntimeError("bootprobe stub readback mismatch")

    mp._eq_bytes(c, RING_VA, b"\x00" * 32)
    if mp._dq_bytes(c, RING_VA, 32) != b"\x00" * 32:
        raise RuntimeError("bootprobe ring clear failed")

    cur_q = struct.unpack("<Q", mp._dq_bytes(c, SITE_QADDR, 8))[0]
    if cur_q not in (ORIG_QWORD, armed_q):
        raise RuntimeError(
            "site qword 0x%x holds 0x%016x, expected stock 0x%016x (firmware differs - abort)"
            % (SITE_QADDR, cur_q, ORIG_QWORD))
    if cur_q != armed_q:
        mp._eq_bytes(c, SITE_QADDR, struct.pack("<Q", armed_q))
        rb = struct.unpack("<Q", mp._dq_bytes(c, SITE_QADDR, 8))[0]
        if rb != armed_q:
            raise RuntimeError("site patch readback mismatch: 0x%016x" % rb)
    print("[%s] BOOTPROBE ARMED: 0x%x (preserved bl 0x11EE01980; 0x%x -> b 0x%x)"
          % (port, SITE_QADDR, SITE, PROBE_VA))
    return {"site_qaddr": SITE_QADDR, "armed_qword": armed_q, "ring_va": RING_VA}


def status_on_console(c) -> dict:
    """Read bootprobe site state & ring telemetry over an open Console handle."""
    mp._cmd(c, "", 0.3)
    raw = mp._dq_bytes(c, RING_VA, 32)
    cur_q = struct.unpack("<Q", mp._dq_bytes(c, SITE_QADDR, 8))[0]
    armed_q = build_site_qword()
    state = "ARMED" if cur_q == armed_q else ("STOCK" if cur_q == ORIG_QWORD else "OTHER")
    info = decode_ring(raw)
    info["state"] = state
    info["site_qword"] = cur_q
    return info


def disarm_on_console(c, port: str) -> None:
    """Restore stock qword at SITE_QADDR and zero the telemetry ring."""
    mp._cmd(c, "", 0.3)
    mp._eq_bytes(c, SITE_QADDR, struct.pack("<Q", ORIG_QWORD))
    rb = struct.unpack("<Q", mp._dq_bytes(c, SITE_QADDR, 8))[0]
    if rb != ORIG_QWORD:
        raise RuntimeError("bootprobe restore failed: 0x%016x" % rb)
    mp._eq_bytes(c, RING_VA, b"\x00" * 32)
    print("[%s] bootprobe restored 0x%x to stock 0x%016x" % (port, SITE_QADDR, ORIG_QWORD))


def cmd_install(args):
    blob = build_stub()
    for ln in verify_stub(blob):
        print("  " + ln)
    c, port = mp._open_console(args.port)
    try:
        arm_on_console(c, port, check_identity=True)
    finally:
        c.close()


def cmd_status(args):
    c, port = mp._open_console(args.port)
    try:
        info = status_on_console(c)
        print("[%s] site 0x%x = 0x%016x (%s)" % (port, SITE_QADDR, info["site_qword"], info["state"]))
        print("  last_rc      0x%08x  (%d)" % (info["last_rc"], info["last_rc"]))
        print("  hits         %d" % info["hits"])
        print("  bootmgr_this 0x%016x" % info["bootmgr_this"])
        print("  codec_obj    0x%016x" % info["codec_obj"])
    finally:
        c.close()


def cmd_uninstall(args):
    c, port = mp._open_console(args.port)
    try:
        disarm_on_console(c, port)
    finally:
        c.close()


def cmd_selftest(_args):
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)

    blob = build_stub()
    lines = verify_stub(blob)
    for ln in lines:
        print("  " + ln)
    print("stub %dB (<= %dB ring offset)" % (len(blob), RING_VA - PROBE_VA))

    # 1. Verify 8-byte aligned site patch preserves bl 0x11EE01980 and branches to PROBE_VA
    armed_q = build_site_qword()
    insns = list(md.disasm(struct.pack("<Q", armed_q), SITE_QADDR))
    assert len(insns) == 2, insns
    assert insns[0].address == SITE_QADDR and insns[0].mnemonic == "bl" and "0x11ee01980" in insns[0].op_str, insns[0]
    assert insns[1].address == SITE and insns[1].mnemonic == "b" and f"0x{PROBE_VA:x}" in insns[1].op_str, insns[1]
    print("  site qword OK: 0x%x -> %s %s ; 0x%x -> %s %s" % (
        insns[0].address, insns[0].mnemonic, insns[0].op_str,
        insns[1].address, insns[1].mnemonic, insns[1].op_str))

    # 2. Cross-check ORIG_QWORD against postboot3_r firmware partition when available
    require_fw = getattr(_args, "require_fw", False)
    p09_path = mp._find_partition09()
    if p09_path is None:
        if require_fw:
            raise SystemExit("SELFTEST FAILED: missing 09_postboot3_r.bin (see firmware/README.md)")
        print("  [SKIP] 09_postboot3_r.bin not present -> skipped firmware byte cross-check")
    else:
        with open(p09_path, "rb") as fh:
            fh.seek(SITE_QADDR - P09_BASE)
            fw_q = struct.unpack("<Q", fh.read(8))[0]
        assert fw_q == ORIG_QWORD, f"postboot3_r mismatch: 0x{fw_q:016x} != 0x{ORIG_QWORD:016x}"
        print("  postboot3_r (%s) cross-check OK: 0x%x == 0x%016x" % (os.path.basename(p09_path), SITE_QADDR, fw_q))

    # 3. Verify ring decode layout (<IIQQ)
    sample = struct.pack("<IIQQQ", 0xDEADBEEF, 7, 0x116000010, 0x116000020, 0)
    d = decode_ring(sample)
    assert d == {"last_rc": 0xDEADBEEF, "hits": 7, "bootmgr_this": 0x116000010, "codec_obj": 0x116000020}, d
    print("  ring <IIQQ roundtrip OK")
    print("SELFTEST PASS!")
    return 0


def main():
    ap = argparse.ArgumentParser(description="DC-S9 FW0210 ProResCodec_Activate boot probe (RAM-only)")
    ap.add_argument("cmd", choices=["install", "status", "uninstall", "selftest"])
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
