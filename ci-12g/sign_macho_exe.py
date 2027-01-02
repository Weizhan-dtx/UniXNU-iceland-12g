#!/usr/bin/env python3
"""Ad-hoc 4 KiB page sign a bare Mach-O executable on Linux and emit its 20-byte CDHash."""
import argparse
import importlib.util
import hashlib
import struct
import subprocess
import sys
from pathlib import Path


def load_helpers(repo_root: Path):
    p = repo_root / "tools" / "build_nativemetal_bundle.py"
    spec = importlib.util.spec_from_file_location("nmb_sign_helpers", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.parse_macho_code_limit, mod.build_superblob


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--identifier", default="org.unixnu.wifi.supplicant")
    ap.add_argument("--toolchain", default="/opt/unixnu-linux", type=Path)
    ap.add_argument("--cdhash-out", required=True, type=Path)
    args = ap.parse_args()

    parse_macho_code_limit, build_superblob = load_helpers(Path(__file__).resolve().parents[1])
    codesign_alloc = args.toolchain / "CommandLineTools/usr/bin/codesign_allocate"
    assert codesign_alloc.is_file(), f"missing codesign_allocate at {codesign_alloc}"

    raw0 = args.exe.read_bytes()
    assert struct.unpack_from("<I", raw0, 0)[0] == 0xfeedfacf, "input is not a 64-bit Mach-O"
    code_limit0, text_off0, text_sz0, _, _, _ = parse_macho_code_limit(raw0)
    info_plist = b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict/></plist>'
    code_res = b'<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict/></plist>'
    est_sb, _ = build_superblob(raw0, (code_limit0 + 15) & ~15, text_off0, text_sz0, args.identifier, info_plist, code_res)
    alloc_sz = ((len(est_sb) + 4095) // 4096) * 4096

    tmp_exe = args.out.with_suffix(".alloc-tmp")
    subprocess.run([str(codesign_alloc), "-i", str(args.exe), "-a", "arm64e", str(alloc_sz), "-o", str(tmp_exe)], check=True)
    raw1 = bytearray(tmp_exe.read_bytes())
    tmp_exe.unlink(missing_ok=True)

    code_limit1, text_off1, text_sz1, sig_off, sig_doff, sig_dsz = parse_macho_code_limit(bytes(raw1))
    assert sig_off != 0 and sig_dsz >= len(est_sb) or sig_dsz >= alloc_sz, (sig_off, sig_dsz, len(est_sb))
    sb, cdhash = build_superblob(bytes(raw1), code_limit1, text_off1, text_sz1, args.identifier, info_plist, code_res)
    assert len(sb) <= sig_dsz, (len(sb), sig_dsz)
    raw1[sig_doff:sig_doff + len(sb)] = sb
    raw1[sig_doff + len(sb):sig_doff + sig_dsz] = b"\x00" * (sig_dsz - len(sb))

    # Self-check: re-parse embedded SuperBlob and confirm CDHash matches sha256(CodeDirectory)[:20]
    sb_out = bytes(raw1[sig_doff:sig_doff + sig_dsz])
    magic, sb_len, cnt = struct.unpack(">III", sb_out[:12])
    assert magic == 0xfade0cc0 and cnt == 3, (hex(magic), cnt)
    cd_type, cd_off = struct.unpack(">II", sb_out[12:20])
    assert cd_type == 0 and sb_out[cd_off:cd_off + 4] == b"\xfa\xde\x0c\x02"
    cd_len = struct.unpack(">I", sb_out[cd_off + 4:cd_off + 8])[0]
    assert hashlib.sha256(sb_out[cd_off:cd_off + cd_len]).digest()[:20] == cdhash

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(bytes(raw1))
    args.out.chmod(0o755)
    args.cdhash_out.write_text(cdhash.hex() + "\n", encoding="utf-8")
    print(f"SIGNED {args.out} ({args.out.stat().st_size} B) identifier={args.identifier} CDHash={cdhash.hex()}", flush=True)


if __name__ == "__main__":
    main()
