#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Collect and validate local OPD2513 (iceland) proprietary firmware into inputs/.

Zero proprietary binaries are included in or downloaded by this script.
Point --source-dir at your own locally extracted stock vendor / firmware_mnt / bt_firmware dumps.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import shutil
import sys

FIRMWARE_GROUPS = {
    "gpu-fw": {
        "required": True,
        "files": ("gen80200_aqe.fw", "gen80200_gmu.bin", "gen80200_sqe.fw", "gen80200_zap.mbn"),
    },
    "touch-fw": {
        "required": True,
        "files": ("FW_NT36536_HUAXING.img",),
    },
    "wifi-fw": {
        "required": False,
        "files": ("amss20.bin", "m3.bin", "aux_ucode.bin", "bdwlan.elf", "regdb.bin", "qdss_trace_config.cfg"),
    },
    "bt-fw": {
        "required": False,
        "files": ("brhbtfw20.tlv", "brhbtnv20.bin"),
    },
    "adsp-fw": {
        "required": False,
        "files": ("adsp.mdt", "adsp_dtbs.elf", "adspr.jsn", "adsps.jsn", "adspua.jsn"),
    },
}


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def index_sources(source_dirs: list[pathlib.Path]) -> dict[str, pathlib.Path]:
    wanted = {fname for g in FIRMWARE_GROUPS.values() for fname in g["files"]}
    found: dict[str, pathlib.Path] = {}
    for root in source_dirs:
        if not root.is_dir():
            print(f"WARN: source dir does not exist: {root}", file=sys.stderr)
            continue
        for p in root.rglob("*"):
            if p.is_file() and p.name in wanted and p.name not in found:
                found[p.name] = p
    return found


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source-dir", action="append", type=pathlib.Path, default=[],
                    help="Extracted stock partition directory (repeatable, e.g. vendor/firmware, firmware_mnt, bt_firmware)")
    ap.add_argument("--out", required=True, type=pathlib.Path,
                    help="Destination inputs/ directory (keep outside Git repos!)")
    ap.add_argument("--check-only", action="store_true",
                    help="Only verify existing files in --out without copying")
    ap.add_argument("--manifest", type=pathlib.Path, default=None,
                    help="Optional JSON manifest path (default: <out>/firmware-manifest.json)")
    args = ap.parse_args()

    out = args.out.expanduser().resolve()
    if not args.check_only and not args.source_dir:
        ap.error("--source-dir is required unless --check-only is set")

    repo_root = pathlib.Path(__file__).resolve().parent.parent
    if not args.check_only and repo_root in out.parents:
        raise SystemExit(f"Refusing to place proprietary firmware inside repo tree: {out}")

    index = {} if args.check_only else index_sources([d.expanduser().resolve() for d in args.source_dir])
    manifest: dict[str, dict[str, dict[str, object]]] = {}
    missing_req: list[str] = []
    missing_opt: list[str] = []

    for group, spec in FIRMWARE_GROUPS.items():
        gdir = out / group
        manifest[group] = {}
        for fname in spec["files"]:
            dst = gdir / fname
            if not args.check_only and fname in index:
                gdir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(index[fname], dst)
            if dst.is_file() and dst.stat().st_size > 0:
                digest = sha256_file(dst)
                size = dst.stat().st_size
                manifest[group][fname] = {"size": size, "sha256": digest}
                print(f"[OK  ] {group}/{fname}  {size} B  sha256={digest[:16]}...")
            else:
                tag = "MISS" if spec["required"] else "OPT "
                print(f"[{tag}] {group}/{fname}")
                if spec["required"]:
                    missing_req.append(f"{group}/{fname}")
                else:
                    missing_opt.append(f"{group}/{fname}")

    if not args.check_only:
        manifest_path = args.manifest or (out / "firmware-manifest.json")
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote manifest: {manifest_path}")

    if missing_opt:
        print(f"NOTE: {len(missing_opt)} optional firmware file(s) missing (Wi-Fi/BT/ADSP runtime features need them).")
    if missing_req:
        print(f"ERROR: {len(missing_req)} required firmware file(s) missing: {', '.join(missing_req)}", file=sys.stderr)
        return 1
    print("SUCCESS: all required OPD2513 firmware files verified locally.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
