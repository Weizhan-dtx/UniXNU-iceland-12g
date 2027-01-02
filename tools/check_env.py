#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Preflight environment, workspace, symlink, and firmware checker for YouNiXNU OPD2513 (iceland).

Pure text / zero binaries. Does not download or embed proprietary firmware or Apple assets.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import shutil
import subprocess
import sys

REQUIRED_HOST_TOOLS = (
    "git", "python3", "repo", "cmake", "ninja", "meson", "dtc", "unifdef",
    "llvm-ar", "ld.lld", "clang", "mcopy", "mformat", "zstd", "gzip", "lz4",
)
OPTIONAL_HOST_TOOLS = ("adb", "fastboot", "cargo")

REQUIRED_COMPONENTS = (
    ("kits", "IcelandDriverBuild"),
    ("drivers", "IcelandStorage"),
    ("drivers", "Adreno840"),
    ("drivers", "IcelandDisplay"),
    ("drivers", "IcelandTouch"),
    ("drivers", "IcelandUsb"),
    ("drivers", "IcelandAudio"),
    ("drivers", "IcelandWifi"),
    ("drivers", "IcelandBluetooth"),
    ("drivers", "IcelandPogo"),
    ("drivers", "IcelandPower"),
    ("drivers", "IcelandAcm"),
    ("drivers", "IcelandIris"),
    ("drivers", "IcelandCamera"),
)

REQUIRED_FW = {
    "gpu-fw": ("gen80200_aqe.fw", "gen80200_gmu.bin", "gen80200_sqe.fw", "gen80200_zap.mbn"),
    "touch-fw": ("FW_NT36536_HUAXING.img",),
}
OPTIONAL_FW = {
    "wifi-fw": ("amss20.bin", "m3.bin", "aux_ucode.bin", "bdwlan.elf", "regdb.bin", "qdss_trace_config.cfg"),
    "bt-fw": ("brhbtfw20.tlv", "brhbtnv20.bin"),
    "adsp-fw": ("adsp.mdt", "adsp_dtbs.elf", "adspr.jsn", "adsps.jsn", "adspua.jsn"),
}

UPSTREAM_REPOS = (
    ("YouNiXNU docs", "https://github.com/YouNiXNU/docs"),
    ("YouNiXNU manifest", "https://github.com/YouNiXNU/manifest"),
    ("YouNiXNU kernel_common", "https://github.com/YouNiXNU/kernel_common"),
    ("UniXNU (legacy scripts / dual_sys / data seed)", "https://github.com/UniXNU/UniXNU"),
    ("NativeMetal", "https://github.com/UniXNU/NativeMetal"),
    ("UEFI base (Mu-Silicium)", "https://github.com/Project-Silicium/Mu-Silicium"),
    ("SM8850 common platform", "https://github.com/zhangxucheng018/UniXNU-sm8850-common"),
    ("XNU OSS (tag xnu-12377.121.6)", "https://github.com/apple-oss-distributions/xnu"),
)

EXPECTED_ATH12K_SYMLINKS = 263


def status(ok: bool, label: str, detail: str = "", warn: bool = False) -> bool:
    tag = "OK" if ok else ("WARN" if warn else "FAIL")
    suffix = f"  ({detail})" if detail else ""
    print(f"[{tag:4s}] {label}{suffix}")
    return ok or warn


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ws", type=pathlib.Path, default=None, help="YouNiXNU workspace root (e.g. ~/younixnu-ws)")
    ap.add_argument("--inputs", type=pathlib.Path, default=None, help="Firmware inputs/ dir (defaults to <ws>/inputs)")
    ap.add_argument("--toolchain", type=pathlib.Path,
                    default=pathlib.Path(os.environ.get("UNIXNU_TOOLCHAIN", "/opt/unixnu-linux")),
                    help="Cross toolchain root (default: $UNIXNU_TOOLCHAIN or /opt/unixnu-linux)")
    ap.add_argument("--sdk", type=pathlib.Path,
                    default=pathlib.Path(os.environ["ICELAND_MACOS_SDK"]) if os.environ.get("ICELAND_MACOS_SDK") else None,
                    help="macOS SDK path (default: $ICELAND_MACOS_SDK)")
    ap.add_argument("--show-upstreams", action="store_true", help="Print verified upstream repository URLs")
    args = ap.parse_args()

    failures = 0
    print("=== 1. Host tools ===")
    for name in REQUIRED_HOST_TOOLS:
        p = shutil.which(name)
        if not status(bool(p), f"tool:{name}", p or "missing"):
            failures += 1
    for name in OPTIONAL_HOST_TOOLS:
        p = shutil.which(name)
        status(bool(p), f"tool:{name} (optional)", p or "not found", warn=True)

    print("\n=== 2. Cross toolchain & macOS SDK ===")
    clt_bin = args.toolchain / "CommandLineTools/usr/bin"
    xc_bin = args.toolchain / "XcodeDefault.xctoolchain/usr/bin"
    llvm_clang = args.toolchain / "llvm/bin/clang"
    for label, path in (
        ("UNIXNU_TOOLCHAIN", args.toolchain),
        ("CommandLineTools ld", clt_bin / "ld"),
        ("codesign_allocate", clt_bin / "codesign_allocate"),
        ("iig", xc_bin / "iig"),
        ("CROSS_CLANG", llvm_clang),
    ):
        if not status(path.exists(), label, str(path)):
            failures += 1

    if llvm_clang.is_file():
        r = subprocess.run(
            [str(llvm_clang), "-target", "arm64e-apple-ios27.0",
             "-fptrauth-function-pointer-type-discrimination", "-x", "c", "-", "-c", "-o", "/dev/null"],
            input=b"int ok(void) { return 0; }\n",
            capture_output=True,
        )
        err_line = r.stderr.decode(errors="replace").strip().splitlines()
        detail = "supported" if r.returncode == 0 else (err_line[0][:120] if err_line else "failed")
        if not status(r.returncode == 0, "CROSS_CLANG ptrauth flag", detail):
            failures += 1

    if args.sdk is not None:
        if not status((args.sdk / "SDKSettings.plist").is_file() or args.sdk.is_dir(), "ICELAND_MACOS_SDK", str(args.sdk)):
            failures += 1
    else:
        status(False, "ICELAND_MACOS_SDK", "unset (pass --sdk or export ICELAND_MACOS_SDK)", warn=True)

    print("\n=== 3. Recommended build env vars ===")
    for k, want in (("DARWIN_TRIPLE", "arm64e-apple-ios27.0"), ("UNIXNU_SDK_VERSION", "27.0")):
        val = os.environ.get(k, "")
        status(val == want, f"env:{k}", val or f"unset (expected {want})", warn=True)

    if args.ws is not None:
        ws = args.ws.expanduser().resolve()
        print(f"\n=== 4. YouNiXNU workspace ({ws}) ===")
        if not ws.is_dir():
            status(False, "workspace root", "directory does not exist")
            failures += 1
        else:
            status(not str(ws).startswith("/mnt/"), "ext4 filesystem path",
                   "ok" if not str(ws).startswith("/mnt/") else "avoid /mnt/* NTFS for builds/symlinks", warn=True)
            for label, rel in (
                ("external/unixnu", "external/unixnu"),
                ("kernel/common", "kernel/common"),
                ("components.toml", "external/unixnu/components.toml"),
                ("products.toml", "device/oneplus/iceland/products.toml"),
                ("build-xnu-4k-baseline.sh", "external/unixnu/scripts/build-xnu-4k-baseline.sh"),
            ):
                p = ws / rel
                if not status(p.exists(), label, str(p)):
                    failures += 1

            missing_comp = [f"{kind}/{cid}" for kind, cid in REQUIRED_COMPONENTS if not (ws / "external" / kind / cid).is_dir()]
            if not status(not missing_comp, "14 iceland components",
                          "all present" if not missing_comp else f"missing: {', '.join(missing_comp)}"):
                failures += 1

            ath_out = ws / "external/unixnu-sheng/drivers/Ath12kWifi/out"
            if ath_out.is_dir():
                sym_cnt = sum(1 for p in ath_out.rglob("*") if p.is_symlink())
                status(sym_cnt >= EXPECTED_ATH12K_SYMLINKS, "Ath12kWifi/out relative symlinks",
                       f"{sym_cnt}/{EXPECTED_ATH12K_SYMLINKS}", warn=(sym_cnt < EXPECTED_ATH12K_SYMLINKS))
            else:
                status(False, "Ath12kWifi/out", f"missing ({ath_out})", warn=True)

            inputs_dir = (args.inputs or (ws / "inputs")).expanduser().resolve()
            print(f"\n=== 5. Firmware inputs ({inputs_dir}) ===")
            for group, names in REQUIRED_FW.items():
                miss = [n for n in names if not (inputs_dir / group / n).is_file()]
                status(not miss, f"required:{group}", "all present" if not miss else f"missing: {', '.join(miss)}", warn=True)
            for group, names in OPTIONAL_FW.items():
                miss = [n for n in names if not (inputs_dir / group / n).is_file()]
                status(not miss, f"optional:{group}", "all present" if not miss else f"missing {len(miss)}/{len(names)}", warn=True)

    if args.show_upstreams or args.ws is None:
        print("\n=== Verified upstream repositories ===")
        for label, url in UPSTREAM_REPOS:
            print(f"  - {label}: {url}")

    print(f"\nResult: {'PASS' if failures == 0 else f'FAIL ({failures} required check(s) failed)'}")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
