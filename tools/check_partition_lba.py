#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Strictly READ-ONLY partition/LBA verifier and backup command printer for OPD2513 (iceland).

NEVER writes to any block device, NEVER flashes partitions, NEVER switches A/B slots.
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys
import tomllib

MIN_UNIXNU_GIB = 128.0
DEFAULT_LBA_BYTES = 4096


def print_backup_commands() -> None:
    print("""=== READ-ONLY Backup & Firmware Export Commands (HUMAN REVIEW REQUIRED) ===
# Replace <SERIAL> with your OPD2513 serial from `adb devices`.
# Do NOT run any `fastboot flash` or `fastboot set_active` commands!

# 1. Record unlocked status, current slot (A/B), and max-download-size
adb -s <SERIAL> reboot bootloader
fastboot -s <SERIAL> getvar all > fastboot_getvar.txt 2>&1

# 2. From rooted Android, dump critical stock partitions & GPT headers (read-only dd):
for p in boot_a boot_b init_boot_a init_boot_b vendor_boot_a vendor_boot_b dtbo_a dtbo_b; do
  adb -s <SERIAL> shell "su -c 'dd if=/dev/block/by-name/$p of=/data/local/tmp/$p.img bs=4M && chmod 644 /data/local/tmp/$p.img'"
  adb -s <SERIAL> pull "/data/local/tmp/$p.img" "./backups/$p.img"
  adb -s <SERIAL> shell "su -c 'rm -f /data/local/tmp/$p.img'"
done

for lun in sda sdb sdc sdd sde sdf; do
  adb -s <SERIAL> shell "su -c 'dd if=/dev/block/$lun of=/data/local/tmp/gpt_$lun.bin bs=4096 count=256 && chmod 644 /data/local/tmp/gpt_$lun.bin'"
  adb -s <SERIAL> pull "/data/local/tmp/gpt_$lun.bin" "./backups/gpt_$lun.bin"
  adb -s <SERIAL> shell "su -c 'rm -f /data/local/tmp/gpt_$lun.bin'"
done

# 3. Export stock partition table text for check_partition_lba.py (read-only):
adb -s <SERIAL> shell "su -c 'sgdisk --print /dev/block/sda'" > sgdisk_sda.txt

# 4. Copy firmware directories out of rooted Android (read-only):
adb -s <SERIAL> pull /vendor/firmware ./fw_dump/vendor_firmware
adb -s <SERIAL> pull /vendor/firmware_mnt/image ./fw_dump/firmware_mnt_image
adb -s <SERIAL> pull /vendor/bt_firmware/image ./fw_dump/bt_firmware_image

# 5. Collect and SHA-256 verify into <ws>/inputs (outside Git repos):
python3 tools/extract_opd2513_fw.py \\
  --source-dir ./fw_dump/vendor_firmware \\
  --source-dir ./fw_dump/firmware_mnt_image \\
  --source-dir ./fw_dump/bt_firmware_image \\
  --out ~/younixnu-ws/inputs
""")


def parse_sgdisk(text: str) -> list[dict[str, object]]:
    """Parse `sgdisk --print /dev/block/sda` lines."""
    parts = []
    # Example: "  20        10000000       88643199   300.0 GiB   0700  unixnu"
    pat = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+([0-9.]+\s+\S+)\s+([0-9A-Fa-f]+)\s+(.+?)\s*$")
    for line in text.splitlines():
        m = pat.match(line)
        if m:
            parts.append({
                "num": int(m.group(1)),
                "start": int(m.group(2)),
                "end": int(m.group(3)),
                "size_text": m.group(4),
                "code": m.group(5),
                "name": m.group(6).strip(),
            })
    return parts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sgdisk-file", type=pathlib.Path, default=None,
                    help="Saved output of `sgdisk --print /dev/block/sda` (read-only text file)")
    ap.add_argument("--board-toml", type=pathlib.Path, default=None,
                    help="Path to external/unixnu-iceland/board.toml to compare [userdata] LBA")
    ap.add_argument("--lba-bytes", type=int, default=DEFAULT_LBA_BYTES, help="Logical sector size (default: 4096)")
    ap.add_argument("--show-backup-cmds", action="store_true",
                    help="Print read-only backup & firmware export command templates")
    args = ap.parse_args()

    if args.show_backup_cmds:
        print_backup_commands()
        if args.sgdisk_file is None:
            return 0

    if args.sgdisk_file is None:
        ap.error("Pass --sgdisk-file <path> or --show-backup-cmds")

    text = args.sgdisk_file.read_text(encoding="utf-8", errors="replace")
    parts = parse_sgdisk(text)
    if not parts:
        print("ERROR: Could not parse any partition entries from sgdisk output.", file=sys.stderr)
        return 1

    print(f"Parsed {len(parts)} partition(s) (assuming lba_bytes={args.lba_bytes}):")
    unixnu = None
    for p in parts:
        gib = (int(p["end"]) - int(p["start"]) + 1) * args.lba_bytes / (1024 ** 3)
        print(f"  #{p['num']:2d}  {p['name']:24s}  [{p['start']} .. {p['end']}]  ~{gib:.2f} GiB")
        if str(p["name"]).lower() == "unixnu":
            unixnu = p

    # Overlap check
    sorted_p = sorted(parts, key=lambda x: int(x["start"]))
    overlaps = []
    for a, b in zip(sorted_p, sorted_p[1:]):
        if int(a["end"]) >= int(b["start"]):
            overlaps.append((a["name"], b["name"]))
    if overlaps:
        print(f"[FAIL] Overlapping partitions detected: {overlaps}", file=sys.stderr)
        return 1
    print("[OK  ] No overlapping LBA ranges.")

    if unixnu is None:
        print("[FAIL] No partition named 'unixnu' found. Do NOT flash userdata-root.img into Android 'userdata'!")
        return 1

    gib = (int(unixnu["end"]) - int(unixnu["start"]) + 1) * args.lba_bytes / (1024 ** 3)
    if gib < MIN_UNIXNU_GIB:
        print(f"[WARN] 'unixnu' is {gib:.2f} GiB (< recommended {MIN_UNIXNU_GIB:.0f} GiB).")
    else:
        print(f"[OK  ] 'unixnu' partition #{unixnu['num']}: [{unixnu['start']} .. {unixnu['end']}] (~{gib:.2f} GiB)")

    if args.board_toml is not None:
        cfg = tomllib.loads(args.board_toml.read_text(encoding="utf-8"))
        ud = cfg.get("userdata", {})
        bl_start, bl_end, bl_bs = ud.get("first_lba"), ud.get("last_lba"), ud.get("lba_bytes")
        print(f"board.toml [userdata]: first_lba={bl_start} last_lba={bl_end} lba_bytes={bl_bs}")
        if (bl_start, bl_end, bl_bs) == (unixnu["start"], unixnu["end"], args.lba_bytes):
            print("[OK  ] board.toml [userdata] matches your actual 'unixnu' partition exactly.")
        else:
            print("[FAIL] board.toml [userdata] DOES NOT match your actual 'unixnu' partition!")
            print(f"       Update board.toml to: first_lba = {unixnu['start']}, last_lba = {unixnu['end']}, lba_bytes = {args.lba_bytes}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
