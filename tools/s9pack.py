#!/usr/bin/env python3
"""s9pack.py - S9C1 / S9A2 / S9M1 container pack, inspect, selftest (firmware 0210)"""
import argparse, struct, sys, os

FNV_OFFSET, FNV_PRIME = 0x811C9DC5, 0x01000193
MAGIC = {b"S9C1": 0x10, b"S9A2": 0x40, b"S9M1": 0x40}
API = 0x210

def fnv1a32(buf):
    h = FNV_OFFSET
    for b in buf:
        h = ((h ^ b) * FNV_PRIME) & 0xFFFFFFFF
    return h

def pack_c1(payload):
    assert len(payload) <= 2016 and len(payload) % 4 == 0, "S9C1: <=2016 and 4-byte aligned"
    return struct.pack("<IIII", 0x31433953, len(payload), fnv1a32(payload), API) + payload

def pack_a2(payload):
    assert len(payload) % 4 == 0, "S9A2: 4-byte aligned"
    head = struct.pack("<IIII", 0x32413953, len(payload), fnv1a32(payload), API)
    return head + bytes(0x40 - len(head)) + payload

def pack_m1(payload, name, flags=0, mode_tag=0, hints=None):
    if len(payload) < 0x1000:                 # 官方下限 4 KiB，短载荷补零
        payload = payload + bytes(0x1000 - len(payload))
    assert 0x1000 <= len(payload) <= 0x400000, "S9M1: 4KiB..4MiB"
    assert len(payload) % 4 == 0, "S9M1: 4-byte aligned"
    nm = name.encode("ascii")[:0x14]
    h = bytearray(0x40)
    struct.pack_into("<IIII", h, 0x00, 0x314D3953, len(payload), fnv1a32(payload), 1)
    if hints:
        h[0x10:0x20] = hints
    h[0x20:0x20 + len(nm)] = nm
    struct.pack_into("<I", h, 0x34, flags)
    struct.pack_into("<I", h, 0x38, API)
    struct.pack_into("<I", h, 0x3C, mode_tag)
    return bytes(h) + payload

def inspect(path):
    d = open(path, "rb").read()
    magic = d[:4]
    if magic not in MAGIC:
        print("%s: unknown magic %r" % (path, magic)); return 2
    hl = MAGIC[magic]
    ln, fv = struct.unpack_from("<II", d, 4)
    # S9M1: 0x0C is ver, api lives at 0x38
    api = struct.unpack_from("<I", d, 0x38 if magic == b"S9M1" else 0x0C)[0]
    calc = fnv1a32(d[hl:])
    print(path)
    print("  magic      %s  header=0x%02X" % (magic.decode(), hl))
    print("  payloadLen %d (0x%X)" % (ln, ln))
    print("  fileLen    %d  expect %d  %s" % (len(d), ln + hl, "OK" if len(d) == ln + hl else "MISMATCH"))
    print("  fnv1a32    stored 0x%08X  computed 0x%08X  %s" % (fv, calc, "OK" if fv == calc else "MISMATCH"))
    print("  api        0x%X  %s" % (api, "OK" if api == API else "UNEXPECTED"))
    if magic == b"S9M1":
        ver, = struct.unpack_from("<I", d, 0x0C)
        so, ro, eo, el = struct.unpack_from("<IIII", d, 0x10)
        nm = d[0x20:0x34].split(b"\x00")[0].decode("ascii", "replace")
        fl, = struct.unpack_from("<I", d, 0x34)
        mt, = struct.unpack_from("<I", d, 0x3C)
        print("  ver %d  status_off 0x%X  run_off 0x%X  extra 0x%X/%d  flags %d  mode_tag 0x%X  name '%s'"
              % (ver, so, ro, eo, el, fl, mt, nm))
        ok = (ver == 1 and so <= max(0, ln - 0x100) and ro <= max(0, ln - 0x198)
              and el <= 0x400 and eo + el <= ln and fl in (0, 1, 3, 5))
        print("  header rules %s" % ("OK" if ok else "VIOLATION"))
    if magic == b"S9A2":
        print("  reserved   %s" % ("ALL ZERO OK" if d[0x10:0x40] == bytes(0x30) else "NOT ZERO"))
    if magic == b"S9C1":
        print("  align      %s  cap %s" % ("OK" if ln % 4 == 0 else "BAD", "OK" if ln <= 2016 else "OVER"))
    return 0

def selftest(files):
    bad = 0
    for f in files:
        d = open(f, "rb").read()
        magic = d[:4]
        if magic not in MAGIC:
            print("  skip %s" % f); continue
        hl = MAGIC[magic]
        payload, head = d[hl:], d[:hl]
        if magic == b"S9C1":
            got = pack_c1(payload)
        elif magic == b"S9A2":
            got = pack_a2(payload)
        else:
            nm = head[0x20:0x34].split(b"\x00")[0].decode("ascii", "replace")
            flags, = struct.unpack_from("<I", head, 0x34)
            mode, = struct.unpack_from("<I", head, 0x3C)
            got = pack_m1(payload, nm, flags, mode, hints=head[0x10:0x20])
        same = got == d
        print("  %-26s %s" % (os.path.basename(f), "OK" if same else "DIFF"))
        if not same:
            bad += 1
            for i in range(min(len(got), len(d))):
                if got[i] != d[i]:
                    print("    first diff at 0x%X: got %02X want %02X" % (i, got[i], d[i])); break
    print("selftest: %d/%d OK" % (len(files) - bad, len(files)))
    return 0 if bad == 0 else 1

def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    pk = sp.add_parser("pack")
    pk.add_argument("--kind", required=True, choices=["s9c1", "s9a2", "s9m1"])
    pk.add_argument("--in", dest="src", required=True)
    pk.add_argument("--out", dest="dst", required=True)
    pk.add_argument("--name", default="S9 PLUGIN")
    pk.add_argument("--flags", type=int, default=0)
    ins = sp.add_parser("inspect"); ins.add_argument("files", nargs="+")
    st = sp.add_parser("selftest"); st.add_argument("files", nargs="+")
    a = ap.parse_args()
    if a.cmd == "inspect":
        return max(inspect(f) for f in a.files)
    if a.cmd == "selftest":
        return selftest(a.files)
    payload = open(a.src, "rb").read()
    payload += bytes((4 - len(payload) % 4) % 4)
    if a.kind == "s9c1":
        blob = pack_c1(payload)
    elif a.kind == "s9a2":
        blob = pack_a2(payload)
    else:
        blob = pack_m1(payload, a.name, a.flags)
    os.makedirs(os.path.dirname(os.path.abspath(a.dst)) or ".", exist_ok=True)
    open(a.dst, "wb").write(blob)
    print("packed %s  %d bytes  fnv 0x%08X" % (a.dst, len(blob), fnv1a32(payload)))
    return inspect(a.dst)

if __name__ == "__main__":
    sys.exit(main())
