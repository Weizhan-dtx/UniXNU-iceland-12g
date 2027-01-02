#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Cross-compile ONLY the 11 static Mesa NIR/IR3 compiler libraries for arm64e macOS on Linux/WSL2.

Pure source script (zero binaries included). Parameterized via CLI flags and environment variables.
Produces ZERO Vulkan, ZERO Turnip, ZERO LLVM dependencies (used by NativeMetal cpp/air-to-nir).
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

MESA_LIBS = (
    "src/freedreno/ir3/libfreedreno_ir3.a",
    "src/freedreno/isa/libir3encode.a",
    "src/freedreno/isa/libir3decode.a",
    "src/freedreno/common/libfreedreno_common.a",
    "src/compiler/nir/libnir.a",
    "src/compiler/isaspec/libisaspec.a",
    "src/compiler/libcompiler.a",
    "src/util/libmesa_util.a",
    "src/c11/impl/libmesa_util_c11.a",
    "src/util/libmesa_util_simd.a",
    "src/util/blake3/libblake3.a",
)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mesa-src", required=True, type=Path, help="Local Mesa source checkout root")
    ap.add_argument("--out", required=True, type=Path, help="Output directory (creates cross-file and build/)")
    ap.add_argument("--toolchain", type=Path, default=Path(os.environ.get("UNIXNU_TOOLCHAIN", "/opt/unixnu-linux")))
    ap.add_argument("--sdk", type=Path,
                    default=Path(os.environ["ICELAND_MACOS_SDK"]) if os.environ.get("ICELAND_MACOS_SDK") else None)
    ap.add_argument("--ar", default=shutil.which("llvm-ar") or shutil.which("llvm-ar-18") or "llvm-ar")
    ap.add_argument("--ld64-lld", default=shutil.which("ld64.lld") or shutil.which("ld64.lld-18") or "ld64.lld")
    ap.add_argument("--meson", default=shutil.which("meson") or "meson")
    ap.add_argument("--ninja", default=shutil.which("ninja") or "ninja")
    args = ap.parse_args()

    if args.sdk is None:
        ap.error("--sdk or ICELAND_MACOS_SDK is required")

    tc = args.toolchain.expanduser().resolve()
    sdk = args.sdk.expanduser().resolve()
    mesa_src = args.mesa_src.expanduser().resolve()
    out = args.out.expanduser().resolve()
    clang = str(tc / "llvm/bin/clang")
    clangxx = str(tc / "llvm/bin/clang++")
    clt_bin = str(tc / "CommandLineTools/usr/bin")
    strip_bin = str(tc / "CommandLineTools/usr/bin/strip")

    out.mkdir(parents=True, exist_ok=True)
    flags = [
        "-target", "arm64e-apple-macos26.1",
        "-isysroot", str(sdk),
        "-fstack-protector-strong",
        f"-B{clt_bin}",
        f"-fuse-ld={args.ld64_lld}",
        "-mlinker-version=609",
        "-Qunused-arguments",
    ]
    link_flags = [*flags, "-Wl,-adhoc_codesign"]

    cross_file = out / "mesa-ir3-macos27.cross"
    cross_file.write_text(
        "[binaries]\n"
        f"c = {[clang, *flags]!r}\n"
        f"cpp = {[clangxx, *flags]!r}\n"
        f"objc = {[clang, *flags]!r}\n"
        f"ar = {args.ar!r}\n"
        f"strip = {strip_bin!r}\n"
        "pkg-config = '/usr/bin/false'\n"
        "[host_machine]\n"
        "system = 'darwin'\n"
        "cpu_family = 'aarch64'\n"
        "cpu = 'arm64'\n"
        "endian = 'little'\n"
        "[properties]\n"
        "needs_exe_wrapper = true\n"
        "[built-in options]\n"
        f"c_args = {flags!r}\n"
        f"cpp_args = {flags!r}\n"
        f"objc_args = {flags!r}\n"
        f"c_link_args = {link_flags!r}\n"
        f"cpp_link_args = {link_flags!r}\n"
        f"objc_link_args = {link_flags!r}\n",
        encoding="utf-8",
    )

    build_dir = out / "build"
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("IR3_", "FD_MESA_", "NIR_", "MESA_SHADER_", "TU_"))}
    env.pop("CFLAGS", None)
    env.pop("CXXFLAGS", None)
    env.pop("LDFLAGS", None)

    if not (build_dir / "build.ninja").is_file():
        subprocess.run([
            args.meson, "setup", str(build_dir), str(mesa_src),
            "--wrap-mode=nodownload",
            "--cross-file", str(cross_file),
            "-Dgallium-drivers=", "-Dvulkan-drivers=", "-Dplatforms=macos",
            "-Dglx=disabled", "-Degl=disabled", "-Dgbm=disabled",
            "-Dopengl=false", "-Dgles1=disabled", "-Dgles2=disabled",
            "-Dllvm=disabled", "-Dshared-glapi=disabled", "-Dxmlconfig=disabled",
            "-Dshader-cache=disabled", "-Dtools=freedreno", "-Dbuild-tests=false",
            "-Dvideo-codecs=", "-Dvulkan-layers=", "-Dlibunwind=disabled",
            "-Dlmsensors=disabled", "-Dvalgrind=disabled", "-Dexpat=disabled",
            "-Dzstd=disabled", "-Dbuildtype=release", "-Db_ndebug=true",
        ], env=env, check=True)

    subprocess.run([args.ninja, "-C", str(build_dir), *MESA_LIBS], env=env, check=True)
    for lib in MESA_LIBS:
        p = build_dir / lib
        assert p.is_file(), f"Missing {p}"
        print(f"[OK] {lib} ({p.stat().st_size} B)")
    print("SUCCESS: all 11 arm64e Mesa NIR/IR3 compiler static libs built.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
