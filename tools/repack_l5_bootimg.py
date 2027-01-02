#!/usr/bin/env python3
"""Replace kernel.macho (and optionally kernel.macho.adt) inside an existing
OPD2513/iceland Android bootimg v4 L5 RAM-boot image (UEFI + 200 MiB ICELANDESP FAT32 + FDT trailer).

Zero binaries are stored in this repository; users supply their own base boot.img.
"""
import argparse
import gzip
import hashlib
import pathlib
import struct
import subprocess
import tempfile

FAT32_ESP_SIZE = 209715200
FAT32_ESP_OFFSET = 0x3000E0


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-bootimg", required=True, type=pathlib.Path)
    ap.add_argument("--kernel", required=True, type=pathlib.Path)
    ap.add_argument("--adt", type=pathlib.Path, default=None)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--compress-level", type=int, default=6)
    args = ap.parse_args()

    if args.out.resolve() == args.base_bootimg.resolve():
        raise SystemExit("Refusing to overwrite --base-bootimg in place; choose a separate --out path.")

    data = args.base_bootimg.read_bytes()
    hdr = bytearray(data[:4096])
    if hdr[:8] != b"ANDROID!":
        raise SystemExit("Not an Android boot image.")
    kernel_size, ramdisk_size, _os_ver, header_size = struct.unpack_from("<4I", hdr, 8)
    if ramdisk_size != 0 or header_size != 1584:
        raise SystemExit(f"Unexpected bootimg v4 header: ramdisk_size={ramdisk_size} header_size={header_size}")

    kdata = data[4096 : 4096 + kernel_size]
    fdt_off = kdata.rfind(b"\xd0\x0d\xfe\xed")
    if fdt_off <= 0:
        raise SystemExit("Could not locate FDT trailer magic.")
    raw = gzip.decompress(kdata[:fdt_off])
    fdt_trailer = kdata[fdt_off:]
    if len(raw) - FAT32_ESP_SIZE != FAT32_ESP_OFFSET:
        raise SystemExit(f"Unexpected decompressed payload layout: len={len(raw)}")

    prefix = raw[:FAT32_ESP_OFFSET]
    fat_bytes = raw[FAT32_ESP_OFFSET:]
    kernel_sha = sha256_bytes(args.kernel.read_bytes())

    with tempfile.TemporaryDirectory() as td:
        tdp = pathlib.Path(td)
        fat_file = tdp / "esp.img"
        fat_file.write_bytes(fat_bytes)
        subprocess.run(["mcopy", "-o", "-i", str(fat_file), str(args.kernel), "::/EFI/UniXNU/Payloads/kernel.macho"], check=True)
        chk = tdp / "chk.macho"
        subprocess.run(["mcopy", "-i", str(fat_file), "::/EFI/UniXNU/Payloads/kernel.macho", str(chk)], check=True)
        if sha256_bytes(chk.read_bytes()) != kernel_sha:
            raise SystemExit("FAT32 kernel.macho round-trip SHA-256 mismatch!")

        if args.adt is not None:
            adt_sha = sha256_bytes(args.adt.read_bytes())
            subprocess.run(["mcopy", "-o", "-i", str(fat_file), str(args.adt), "::/EFI/UniXNU/Payloads/kernel.macho.adt"], check=True)
            chk_adt = tdp / "chk.adt"
            subprocess.run(["mcopy", "-i", str(fat_file), "::/EFI/UniXNU/Payloads/kernel.macho.adt", str(chk_adt)], check=True)
            if sha256_bytes(chk_adt.read_bytes()) != adt_sha:
                raise SystemExit("FAT32 kernel.macho.adt round-trip SHA-256 mismatch!")

        new_raw = prefix + fat_file.read_bytes()

    new_gz = gzip.compress(new_raw, compresslevel=args.compress_level, mtime=0)
    new_kdata = new_gz + fdt_trailer
    pad_len = (-len(new_kdata)) % 4096
    struct.pack_into("<I", hdr, 8, len(new_kdata))
    out_bytes = bytes(hdr) + new_kdata + (b"\x00" * pad_len)
    args.out.write_bytes(out_bytes)
    print(f"Wrote {args.out} ({len(out_bytes)} B, sha256={sha256_bytes(out_bytes)})")


if __name__ == "__main__":
    main()
