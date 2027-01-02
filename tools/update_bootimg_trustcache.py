#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Inspect or replace 20-byte SHA-256 CDHashes inside the trustcache v2 module
embedded in an OPD2513/iceland Android bootimg v4 L5 RAM-boot image.

Refuses to overwrite --base-bootimg in place. Zero binaries stored in this repository.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import pathlib
import struct
import sys


def parse_hash(hex_str: str) -> bytes:
    h = hex_str.strip().lower()
    if len(h) != 40:
        raise argparse.ArgumentTypeError(f"CDHash must be 40 hex chars (20 bytes), got {len(h)}")
    return bytes.fromhex(h)


def find_small_tc_v2_modules(raw: bytes) -> list[tuple[int, int, list[bytes]]]:
    """Locate trustcache v2 modules (magic=2, 16B UUID, count 1..64, entry=24B with hash_type=2)."""
    hits = []
    pos = 0
    while True:
        idx = raw.find(b"\x02\x00\x00\x00", pos)
        if idx == -1 or idx + 24 > len(raw):
            break
        count = struct.unpack_from("<I", raw, idx + 20)[0]
        if 1 <= count <= 64 and idx + 24 + count * 24 <= len(raw):
            entries = []
            valid = True
            for i in range(count):
                ent = raw[idx + 24 + i * 24: idx + 24 + (i + 1) * 24]
                if ent[20] != 2 or ent[21] > 4 or ent[23] != 0 or len(set(ent[:20])) < 8:
                    valid = False
                    break
                entries.append(ent[:20])
            if valid:
                hits.append((idx, count, entries))
        pos = idx + 4
    return hits


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--base-bootimg", required=True, type=pathlib.Path)
    ap.add_argument("--list", action="store_true", help="List trustcache v2 modules and exit")
    ap.add_argument("--find", default=None, metavar="HEX", help="Filter/search for a CDHash prefix (e.g. 05663c35)")
    ap.add_argument("--max-show", type=int, default=15, help="Max modules to print with --list (default: 15)")
    ap.add_argument("--replace", default=None, metavar="OLD:NEW",
                    help="Replace 40-hex OLD CDHash with 40-hex NEW CDHash in place")
    ap.add_argument("--out", type=pathlib.Path, default=None, help="Output boot.img path (required with --replace)")
    ap.add_argument("--compress-level", type=int, default=6)
    args = ap.parse_args()

    data = args.base_bootimg.read_bytes()
    hdr = bytearray(data[:4096])
    if hdr[:8] != b"ANDROID!":
        raise SystemExit("Not an Android boot image.")
    kernel_size, ramdisk_size, _, header_size = struct.unpack_from("<4I", hdr, 8)
    if ramdisk_size != 0 or header_size != 1584:
        raise SystemExit(f"Unexpected bootimg v4 header: ramdisk_size={ramdisk_size} header_size={header_size}")

    kdata = data[4096:4096 + kernel_size]
    fdt_off = kdata.rfind(b"\xd0\x0d\xfe\xed")
    if fdt_off <= 0:
        raise SystemExit("Could not locate FDT trailer magic.")
    raw = bytearray(gzip.decompress(kdata[:fdt_off]))
    fdt_trailer = kdata[fdt_off:]

    hits = find_small_tc_v2_modules(bytes(raw))
    # Prefer contiguous trustcache v2 module chains (real trustcache bundles pack modules back-to-back)
    starts = {idx for idx, _, _ in hits}
    ends = {idx + 24 + count * 24 for idx, count, _ in hits}
    chained = [(idx, count, entries) for idx, count, entries in hits
               if (idx in ends) or ((idx + 24 + count * 24) in starts)]
    shown = chained if chained else hits
    if args.find:
        needle = args.find.strip().lower()
        found = [(idx, count, [(i, h) for i, h in enumerate(entries) if needle in h.hex()])
                 for idx, count, entries in hits]
        found = [x for x in found if x[2]]
        print(f"Matched {len(found)} module(s) for '{needle}':")
        for idx, count, matched in found:
            for i, h in matched:
                print(f"  @offset {idx} count={count} [{i}] {h.hex()}")
        return 0 if found else 1
    if args.list or not args.replace:
        print(f"Found {len(shown)} chained trustcache v2 module(s) (total scanned candidates: {len(hits)}):")
        for idx, count, entries in shown[:args.max_show]:
            print(f"  @offset {idx} (count={count}):")
            for i, h in enumerate(entries):
                print(f"    [{i}] {h.hex()}")
        if len(shown) > args.max_show:
            print(f"  ... ({len(shown) - args.max_show} more; pass --max-show N or --find <hex>)")
        return 0

    if args.out is None:
        ap.error("--out is required with --replace")
    if args.out.resolve() == args.base_bootimg.resolve():
        raise SystemExit("Refusing to overwrite --base-bootimg in place; choose a separate --out path.")
    if ":" not in args.replace:
        ap.error("--replace expects OLD:NEW (40 hex chars each)")
    old_h, new_h = (parse_hash(s) for s in args.replace.split(":", 1))

    replaced = 0
    for idx, count, entries in hits:
        for i, h in enumerate(entries):
            if h == old_h:
                off = idx + 24 + i * 24
                raw[off:off + 20] = new_h
                replaced += 1
                print(f"Replaced {old_h.hex()} -> {new_h.hex()} at raw offset {off} (module@{idx}[{i}])")

    if replaced == 0:
        raise SystemExit(f"OLD CDHash {old_h.hex()} not found in any small trustcache v2 module.")

    new_kdata = gzip.compress(bytes(raw), compresslevel=args.compress_level) + fdt_trailer
    struct.pack_into("<I", hdr, 8, len(new_kdata))
    pad = (-len(new_kdata)) % 4096
    out_bytes = bytes(hdr) + new_kdata + bytes(pad)
    assert new_h in gzip.decompress(new_kdata[:len(new_kdata) - len(fdt_trailer)])
    args.out.write_bytes(out_bytes)
    print(f"Wrote {args.out} ({len(out_bytes)} B, sha256={hashlib.sha256(out_bytes).hexdigest()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
