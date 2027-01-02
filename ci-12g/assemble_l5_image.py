#!/usr/bin/env python3
"""Assemble the YouNiXNU L5 RAM-boot image (pure local file ops, zero device writes)."""
import argparse
import base64
import gzip
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import tomllib
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fat32_tool as ft

FW_MAP = {
    "firmware_wifi_peach_bdwlan.elf.b64": "firmware/wifi/peach/bdwlan.elf",
    "firmware_wifi_peach_regdb.bin.b64": "firmware/wifi/peach/regdb.bin",
    "firmware_bt_brhbtfw20.tlv.b64": "firmware/bt/brhbtfw20.tlv",
    "firmware_bt_brhbtnv20.bin.b64": "firmware/bt/brhbtnv20.bin",
}


def build_boot_img(prefix: bytes, fat_vol: bytes, fdt_bytes: bytes, hdr_template: bytearray) -> bytes:
    trailer = struct.pack("<QQ", 0x4F50443235313350, len(fat_vol))
    shim_fd = bytearray(prefix)
    total_len = len(shim_fd) + len(trailer) + len(fat_vol)
    struct.pack_into("<Q", shim_fd, 16, total_len)  # ARM64 header image_size = exact uncompressed span
    combined = bytes(shim_fd) + trailer + fat_vol
    assert len(combined) == total_len
    assert struct.unpack_from("<Q", combined, ft.TOFF)[0] == 0x4F50443235313350
    k_stream = gzip.compress(combined, compresslevel=6, mtime=0) + fdt_bytes
    hdr = bytearray(hdr_template)
    struct.pack_into("<I", hdr, 8, len(k_stream))
    struct.pack_into("<I", hdr, 12, 0)     # ramdisk_size = 0
    struct.pack_into("<I", hdr, 20, 1584)  # header_size = 1584
    k_padded = k_stream + b"\x00" * ((-len(k_stream)) % 4096)
    return bytes(hdr) + k_padded


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-img", required=True, type=Path)
    ap.add_argument("--kernel", required=True, type=Path)
    ap.add_argument("--adt", required=True, type=Path)
    ap.add_argument("--metal-dir", required=True, type=Path)
    ap.add_argument("--fw-b64-dir", required=True, type=Path)
    ap.add_argument("--scripts-root", required=True, type=Path)
    ap.add_argument("--board-toml", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--auto-reboot", default="360")
    ap.add_argument("--vc-text", action="store_true")
    ap.add_argument("--supplicant", type=Path, default=None)
    ap.add_argument("--supplicant-cdhash", type=Path, default=None)
    args = ap.parse_args()

    data = args.base_img.read_bytes()
    if data[:8] != b"ANDROID!":
        raise SystemExit("base image is not an Android boot image")
    hdr = bytearray(data[:4096])
    ksize, rsize, _osver, hsize = struct.unpack_from("<4I", hdr, 8)
    if rsize != 0 or hsize != 1584:
        raise SystemExit(f"Unexpected header: ramdisk_size={rsize} header_size={hsize}")
    kdata = data[4096:4096 + ksize]
    fdt_off = kdata.rfind(b"\xd0\x0d\xfe\xed")
    if fdt_off <= 0:
        raise SystemExit("FDT magic not found")
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    raw = dec.decompress(kdata[:fdt_off]) + dec.flush()
    fdt_bytes = kdata[fdt_off:]

    toff = ft.TOFF
    if struct.unpack_from("<Q", raw, toff)[0] != 0x4F50443235313350:
        raise SystemExit("trailer magic mismatch")
    fsize = struct.unpack_from("<Q", raw, toff + 8)[0]
    fat_old = raw[toff + 16: toff + 16 + fsize]
    files, dirs = ft.parse_and_read_fat(fat_old)
    print("Base FAT files:", {k: len(v) for k, v in files.items()}, flush=True)

    k_src = args.kernel.resolve()
    assert k_src.is_file() and k_src.stat().st_size > 10_000_000, k_src
    adt_src = args.adt.resolve()
    assert adt_src.is_file() and adt_src.stat().st_size > 1000, adt_src
    print(f"New kernel: {k_src} ({k_src.stat().st_size} B), New ADT: {adt_src} ({adt_src.stat().st_size} B)", flush=True)

    bc = tomllib.loads(args.board_toml.read_text(encoding="utf-8"))
    # Keep author BoardConfig boot_args (no data-reset, no LBA/GPT override, dynamic cpufreq=2 & 144Hz lock).
    # Drop only boot-payload-release=1 (pure post-boot RAM release hint; retaining payload pages in 9GB RAM is harmless)
    # so total CommandLine bytes + NUL fit strictly below arm64 BOOT_LINE_LENGTH=1024 (hard XNU limit).
    boot_args = [a for a in bc["board"]["boot_args"] if a != "boot-payload-release=1"]
    boot_args = ["timebase-hz=19200000" if a.startswith("timebase-hz=") else a for a in boot_args]
    boot_args = [a for a in boot_args if not a.startswith("data-persist=") and not a.startswith("opd2513-auto-reboot=")]
    boot_args += ["data-persist=2", "window-auto=0", f"opd2513-auto-reboot={args.auto_reboot}"]
    if args.vc_text and "vc-text=1" not in boot_args:
        boot_args.append("vc-text=1")
    argline = " ".join(boot_args)
    print(f"boot-args ({len(argline.encode('utf-8'))} bytes): {argline}", flush=True)
    assert len(argline.encode("utf-8")) <= 1020, len(argline.encode("utf-8"))

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        km_tmp = tdp / "kernel.macho"
        km_bytes = bytearray(k_src.read_bytes())
        # DarwinBoot ParseKernel requires inner com.apple.kernel cpusubtype == top-level cpusubtype.
        # Static MH_EXECUTE link emits 0x80000002 while IPSW collection header has 0xc0000002 (CPU_SUBTYPE_LIB64).
        # Normalize cpusubtype before seal (header field is outside __text HMAC range; seal runs right after).
        if struct.unpack_from("<I", km_bytes, 12)[0] == 12:
            top_sub = struct.unpack_from("<I", km_bytes, 8)[0]
            pl_off = 32
            pl_end = 32 + struct.unpack_from("<I", km_bytes, 20)[0]
            for _ in range(struct.unpack_from("<I", km_bytes, 16)[0]):
                cmd, ln = struct.unpack_from("<II", km_bytes, pl_off)
                if cmd == 0x80000035:
                    noff = struct.unpack_from("<I", km_bytes, pl_off + 24)[0]
                    nm = bytes(km_bytes[pl_off + noff: km_bytes.index(b"\0", pl_off + noff)])
                    if nm == b"com.apple.kernel":
                        ent_hdr_off = struct.unpack_from("<Q", km_bytes, pl_off + 16)[0]
                        old_sub = struct.unpack_from("<I", km_bytes, ent_hdr_off + 8)[0]
                        if old_sub != top_sub:
                            struct.pack_into("<I", km_bytes, ent_hdr_off + 8, top_sub)
                            print(f"Normalized com.apple.kernel cpusubtype {old_sub:#x} -> {top_sub:#x} for DarwinBoot loader", flush=True)
                pl_off += ln
        km_tmp.write_bytes(km_bytes)
        seal_py = args.scripts_root / "seal-source-crypto-kernel.py"
        assert seal_py.is_file(), seal_py
        env = dict(os.environ, UNIXNU_XNU_ARCH="arm64e")
        env["PYTHONPATH"] = str(args.scripts_root) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
        r = subprocess.run([sys.executable, str(seal_py), str(km_tmp), "--kernel-args", argline],
                           capture_output=True, text=True, env=env)
        if r.returncode != 0:
            print("SEAL STDOUT:\n", r.stdout, flush=True)
            print("SEAL STDERR:\n", r.stderr, flush=True)
            raise SystemExit(f"seal-source-crypto-kernel.py failed rc={r.returncode}")
        print("seal output:", r.stdout.strip(), flush=True)
        new_kernel_bytes = km_tmp.read_bytes()
        json_cands = sorted(tdp.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        assert json_cands, "seal script did not emit crypto-hmac json"
        crypto_json_bytes = json_cands[0].read_bytes()

        new_files = dict(files)
        k_key = next(k for k in new_files if k.lower().endswith("kernel.macho"))
        adt_key = next(k for k in new_files if k.lower().endswith(".adt"))
        trust_key = next(k for k in new_files if k.lower().endswith(".trustcache"))
        addon_key = next(k for k in new_files if k.lower().endswith(".gpuaddon"))
        toml_key = next(k for k in new_files if k.lower().endswith(".toml"))
        cjson_key = next((k for k in new_files if k.endswith(".json") and "crypto" in k.lower()), k_key + ".crypto-hmac.json")

        new_files[k_key] = new_kernel_bytes
        new_files[cjson_key] = crypto_json_bytes
        adt_bytes = bytearray(adt_src.read_bytes())
        def _adt_node_bounds(d, off):
            npr, nch = struct.unpack_from("<II", d, off)
            h_off = off
            off += 8
            props = []
            node_name = ""
            for _ in range(npr):
                pn = bytes(d[off:off+32]).split(b"\0", 1)[0].decode("ascii", "replace")
                sz = struct.unpack_from("<I", d, off + 32)[0]
                if pn == "name":
                    node_name = bytes(d[off+36:off+36+sz]).split(b"\0", 1)[0].decode("ascii", "replace")
                props.append((pn, off + 36, sz))
                off += 36 + ((sz + 3) & ~3)
            end_off = off
            for _ in range(nch):
                end_off = _adt_node_bounds(d, end_off)[2]
            return props, node_name, end_off
        def _fix_seed(d, off):
            props, node_name, _ = _adt_node_bounds(d, off)
            if node_name == "chosen":
                for pn, voff, sz in props:
                    if pn == "random-seed" and sz == 256 and not any(d[voff:voff+sz]):
                        d[voff:voff+sz] = os.urandom(256)
                        print("Filled all-zero /chosen/random-seed in ADT with 256 random bytes (prevents pre-KPRINTF hang)", flush=True)
            nch = struct.unpack_from("<I", d, off + 4)[0]
            cur = off + 8 + sum(36 + ((sz + 3) & ~3) for _, _, sz in props)
            for _ in range(nch):
                cur = _fix_seed(d, cur)
            return cur
        _fix_seed(adt_bytes, 0)
        new_files[adt_key] = bytes(adt_bytes)
        # Keep base scratch-data.img (already contains clean timezone-fixed seed verified on device)

        # Bundle merge: preserve ALL precompiled air-cache .nmir3 files and GPUBundles/NativeAdrenoMetal.publish!
        bundles = [p for p in args.metal_dir.rglob("NativeAdrenoMetal.bundle") if p.is_dir()]
        if not bundles:
            raise SystemExit(f"NativeAdrenoMetal.bundle not found under {args.metal_dir}")
        bundle_dir = bundles[0]
        bname = bundle_dir.name
        ents = ft.parse_addon(new_files[addon_key])
        # Drop old NativeAdrenoMetal binary/plist entries but KEEP air-cache entries and publish marker
        ents = {k: v for k, v in ents.items()
                if not (k.startswith(f"GPUBundles/{bname}/") and "/air-cache/" not in k)}
        # Drop stale online Apple service launch agents that are not part of public offline profile
        ents = {k: v for k, v in ents.items()
                if not any(tag in k for tag in ("music-bridge", "music-sidecar", "airdrop-compat", "corefp-helper"))}
        n_bf = 0
        for f in sorted(bundle_dir.rglob("*")):
            if f.is_file():
                rel = f.relative_to(bundle_dir).as_posix()
                arc = f"GPUBundles/{bname}/{rel}"
                mode = 0o755 if "/MacOS/" in arc else 0o644
                ents[arc] = (mode, f.read_bytes())
                n_bf += 1
        # Publish marker
        ents[f"GPUBundles/{bname}.publish"] = (0o644, b"1\n")

        # Inject original OPD2513 Wi-Fi & BT firmware files into NGPUADD2 (owner Data writes them to /private/var/ngpu/...)
        for bname_f, arc_dest in FW_MAP.items():
            b64_path = args.fw_b64_dir / bname_f
            raw_fw = base64.b64decode(b64_path.read_text(encoding="utf-8"))
            assert len(raw_fw) > 5000, (bname_f, len(raw_fw))
            ents[arc_dest] = (0o644, raw_fw)
            print(f"Injected addon firmware {arc_dest}: {len(raw_fw)} B", flush=True)

        sup_cdhash = None
        if args.supplicant is not None:
            import plistlib
            assert args.supplicant.is_file() and args.supplicant.stat().st_size > 100000, args.supplicant
            assert args.supplicant_cdhash and args.supplicant_cdhash.is_file(), "missing --supplicant-cdhash"
            sup_cdhash = args.supplicant_cdhash.read_text(encoding="utf-8").strip()
            assert re.fullmatch(r"[0-9a-f]{40}", sup_cdhash), sup_cdhash
            ents["bin/unixnu-wpa_supplicant"] = (0o755, args.supplicant.read_bytes())
            shell_cmd = (
                'd=/private/var/tmp/wpa_ctrl; /bin/mkdir -p "$d" 2>/dev/null; '
                'c=/private/var/tmp/unixnu-wpa_supplicant.conf; '
                'if [ ! -f "$c" ]; then /usr/bin/printf "ctrl_interface=/private/var/tmp/wpa_ctrl\\nap_scan=1\\n" > "$c"; fi; '
                'exec /private/var/ngpu/bin/unixnu-wpa_supplicant -D sheng -i en0 -c "$c" -f /private/var/tmp/unixnu-wpa_supplicant.log'
            )
            plist_bytes = plistlib.dumps({
                "Label": "org.unixnu.wifi.supplicant",
                "ProgramArguments": ["/bin/sh", "-c", shell_cmd],
                "RunAtLoad": True,
                "KeepAlive": True,
                "ThrottleInterval": 10,
            }, fmt=plistlib.FMT_XML)
            ents["Library/LaunchDaemons/org.unixnu.wifi.supplicant.plist"] = (0o644, plist_bytes)
            print(f"Injected unixnu-wpa_supplicant ({len(args.supplicant.read_bytes())} B) + LaunchDaemon, CDHash={sup_cdhash}", flush=True)

        new_files[addon_key] = ft.build_addon(ents)
        print(f"Packed new bundle {n_bf} files + air-cache preserved -> total addon entries={len(ents)}", flush=True)

        # Trustcache: append new bundle CDHash to multi-module trustcache file
        cdhash_files = list(args.metal_dir.rglob("NativeAdrenoMetal.cdhash"))
        assert cdhash_files, f"NativeAdrenoMetal.cdhash not found under {args.metal_dir}"
        cdhash = cdhash_files[0].read_text(encoding="utf-8").strip()
        assert re.fullmatch(r"[0-9a-f]{40}", cdhash), cdhash
        print("New Metal bundle CDHash =", cdhash, flush=True)
        old_tr = tdp / "old.trust"
        old_tr.write_bytes(new_files[trust_key])
        new_tr = tdp / "new.trust"
        tappend = args.scripts_root / "trust-append-module.py"
        assert tappend.is_file(), tappend
        hashes = [cdhash] + ([sup_cdhash] if sup_cdhash else [])
        subprocess.run([sys.executable, str(tappend), str(old_tr), str(new_tr), *hashes], check=True, env=env)
        new_files[trust_key] = new_tr.read_bytes()

        # Update unixnu.toml args
        old_toml = new_files[toml_key].decode("utf-8")
        new_toml, nsub = re.subn(r'args\s*=\s*"[^"]*"', lambda m: "args = " + json.dumps(argline), old_toml, count=1)
        if nsub != 1:
            raise SystemExit("args entry not found in unixnu.toml")
        toml_bytes = new_toml.encode("utf-8")
        # UEFI UniXNULib/Config.c reads unixnu.toml via dynamic pool allocation (UniXNUReadFile); no 1420-byte file limit.
        print(f"unixnu.toml size = {len(toml_bytes)} bytes", flush=True)
        assert len(toml_bytes) <= 8192, len(toml_bytes)
        new_files[toml_key] = toml_bytes

        new_vol = ft.build_fat200(new_files, dirs, template_fat=fat_old)
        back, _ = ft.parse_and_read_fat(new_vol)
        assert set(back.keys()) == set(new_files.keys())
        for kk in new_files:
            assert back[kk] == new_files[kk], f"FAT roundtrip mismatch on {kk}"
        print("FAT32 round-trip verification passed for all files!", flush=True)

    img = build_boot_img(raw[:toff], new_vol, fdt_bytes, hdr)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(img)

    # Final self-verification
    b2 = args.out.read_bytes()
    assert b2[:8] == b"ANDROID!"
    ks2, rs2, _, hs2 = struct.unpack_from("<4I", b2, 8)
    assert rs2 == 0 and hs2 == 1584
    kd2 = b2[4096:4096 + ks2]
    fdt2 = kd2.rfind(b"\xd0\x0d\xfe\xed")
    dec2 = zlib.decompressobj(16 + zlib.MAX_WBITS)
    raw2 = dec2.decompress(kd2[:fdt2]) + dec2.flush()
    assert len(raw2) == struct.unpack_from("<Q", raw2, 16)[0], "image_size mismatch"
    assert struct.unpack_from("<Q", raw2, toff)[0] == 0x4F50443235313350
    assert kd2[fdt2:] == fdt_bytes, "FDT trailer changed!"
    print(f"WROTE {args.out} ({len(img)} bytes) sha256={hashlib.sha256(img).hexdigest()}", flush=True)


if __name__ == "__main__":
    main()
