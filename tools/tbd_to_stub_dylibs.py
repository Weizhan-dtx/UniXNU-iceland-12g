#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build minimal arm64e Mach-O stub dylibs from macOS SDK .tbd files so Apple ld64
(built without libtapi) can link arm64e macOS bundles cleanly on Linux/WSL2.

All paths are configured through function arguments or environment variables:
  UNIXNU_TOOLCHAIN, ICELAND_MACOS_SDK, LD64_LLD
"""
from __future__ import annotations

import os
import shutil
import struct
import subprocess
from pathlib import Path
import yaml


def default_toolchain() -> Path:
    return Path(os.environ.get("UNIXNU_TOOLCHAIN", "/opt/unixnu-linux"))


def default_sdk() -> Path:
    sdk = os.environ.get("ICELAND_MACOS_SDK", "")
    if not sdk:
        raise RuntimeError("ICELAND_MACOS_SDK is not set (or pass sdk=...)")
    return Path(sdk)


def default_ld64_lld() -> str:
    return (
        os.environ.get("LD64_LLD")
        or shutil.which("ld64.lld")
        or shutil.which("ld64.lld-21")
        or shutil.which("ld64.lld-18")
        or "ld64.lld"
    )


class TapiLoader(yaml.SafeLoader):
    pass


TapiLoader.add_constructor("!tapi-tbd", lambda l, n: l.construct_mapping(n, deep=True))


def parse_tbd_all(tbd_path: Path):
    text = tbd_path.read_text(errors="replace")
    for doc in yaml.load_all(text, Loader=TapiLoader):
        if isinstance(doc, dict) and "install-name" in doc:
            yield doc


def collect_tbd_symbols(tbd_paths: list[Path], sdk: Path):
    sym_map = {}
    queue = list(tbd_paths)
    seen = set()
    umbrella_of = {}
    for p in tbd_paths:
        if not p.is_file():
            continue
        docs = list(parse_tbd_all(p))
        if not docs:
            continue
        top = docs[0]["install-name"]
        if top.startswith("/usr/lib/system/libsystem_"):
            top = "/usr/lib/libSystem.B.dylib"
        for doc in docs:
            inst = doc["install-name"]
            umbrella_of.setdefault(inst, top)
            for exp in doc.get("reexports", []):
                if not any(t in ("arm64e-macos", "arm64-macos") for t in exp.get("targets", [])):
                    continue
                for lib in exp.get("libraries", []):
                    umbrella_of.setdefault(lib, top)
                    cand = sdk / lib.lstrip("/")
                    for c2 in (cand.with_suffix(".tbd"), Path(str(cand).replace(".dylib", ".tbd"))):
                        if c2.is_file() and c2 not in seen:
                            queue.append(c2)

    idx = 0
    while idx < len(queue):
        p = queue[idx]
        idx += 1
        rp = p.resolve()
        if rp in seen or not rp.is_file():
            continue
        seen.add(rp)
        for doc in parse_tbd_all(rp):
            inst = doc["install-name"]
            top = umbrella_of.get(inst, inst)
            cur_ver = str(doc.get("current-version", "1.0.0"))
            compat_ver = str(doc.get("compatibility-version", "1.0.0"))
            for exp in doc.get("reexports", []):
                if not any(t in ("arm64e-macos", "arm64-macos") for t in exp.get("targets", [])):
                    continue
                for lib in exp.get("libraries", []):
                    umbrella_of.setdefault(lib, top)
                    c3 = Path(str(sdk / lib.lstrip("/")).replace(".dylib", ".tbd"))
                    if c3.is_file() and c3.resolve() not in seen:
                        queue.append(c3)
            for exp in doc.get("exports", []):
                if not any(t in ("arm64e-macos", "arm64-macos") for t in exp.get("targets", [])):
                    continue
                for key in ("symbols", "weak-symbols"):
                    for s in exp.get(key, []):
                        sym_map.setdefault(s, (top, cur_ver, compat_ver, False))
                for cls in exp.get("objc-classes", []):
                    for prefix in ("_OBJC_CLASS_$_", "_OBJC_METACLASS_$_"):
                        sym_map.setdefault(prefix + cls, (top, cur_ver, compat_ver, True))
                for iv in exp.get("objc-ivars", []):
                    sym_map.setdefault("_OBJC_IVAR_$_" + iv, (top, cur_ver, compat_ver, True))
                for eh in exp.get("objc-eh-types", []):
                    sym_map.setdefault("_OBJC_EHTYPE_$_" + eh, (top, cur_ver, compat_ver, True))
    return sym_map


def build_stubs_for_inputs(
    inputs: list[Path],
    out_dir: Path,
    *,
    sdk: Path | None = None,
    clang: str | None = None,
    nm: str | None = None,
    ld64_lld: str | None = None,
) -> list[Path]:
    tc = default_toolchain()
    sdk = sdk or default_sdk()
    clang = clang or str(tc / "llvm/bin/clang")
    nm = nm or str(tc / "CommandLineTools/usr/bin/nm")
    ld64_lld = ld64_lld or default_ld64_lld()

    out_dir.mkdir(parents=True, exist_ok=True)
    undef, defined = set(), set()
    for p in inputs:
        out_u = subprocess.check_output([nm, "-u", "-j", str(p)], text=True, stderr=subprocess.DEVNULL)
        out_d = subprocess.check_output([nm, "-U", "-j", str(p)], text=True, stderr=subprocess.DEVNULL)
        for line in out_u.splitlines():
            s = line.strip()
            if s and not s.endswith(":"):
                undef.add(s)
        for line in out_d.splitlines():
            s = line.strip()
            if s and not s.endswith(":"):
                defined.add(s)
    needed = undef - defined

    tbd_list = [
        sdk / "usr/lib/libSystem.B.tbd",
        sdk / "usr/lib/system/libsystem_platform.tbd",
        sdk / "usr/lib/system/libsystem_c.tbd",
        sdk / "usr/lib/system/libsystem_malloc.tbd",
        sdk / "usr/lib/system/libsystem_kernel.tbd",
        sdk / "usr/lib/system/libsystem_pthread.tbd",
        sdk / "usr/lib/libobjc.A.tbd",
        sdk / "usr/lib/libc++.1.tbd",
        sdk / "usr/lib/libc++abi.tbd",
        sdk / "usr/lib/libz.1.tbd",
        sdk / "System/Library/Frameworks/Foundation.framework/Foundation.tbd",
        sdk / "System/Library/Frameworks/CoreFoundation.framework/CoreFoundation.tbd",
        sdk / "System/Library/Frameworks/Metal.framework/Metal.tbd",
        sdk / "System/Library/Frameworks/IOSurface.framework/IOSurface.tbd",
        sdk / "System/Library/Frameworks/IOKit.framework/IOKit.tbd",
        sdk / "System/Library/Frameworks/OSLog.framework/OSLog.tbd",
        sdk / "System/Library/PrivateFrameworks/IOGPU.framework/IOGPU.tbd",
        sdk / "System/Library/Frameworks/Security.framework/Security.tbd",
    ]
    sym_map = collect_tbd_symbols(tbd_list, sdk)
    libsystem_extra = {
        "_bzero", "_memchr", "_memcmp", "_memcpy", "_memmove", "_memset", "_memset_pattern16",
        "_strchr", "_strcmp", "_strcpy", "_strlen", "_strncmp", "_strncpy", "_strnlen", "_strstr", "_strrchr",
    }
    by_lib: dict[str, list[tuple[str, bool]]] = {}
    missing = []
    for s in sorted(needed):
        if s == "___dso_handle":
            continue
        s_lookup = "_objc_msgSend" if s.startswith("_objc_msgSend$") else s
        if s_lookup in sym_map:
            inst, _, _, is_data = sym_map[s_lookup]
            by_lib.setdefault(inst, []).append((s_lookup, is_data))
        elif s_lookup in libsystem_extra:
            by_lib.setdefault("/usr/lib/libSystem.B.dylib", []).append((s_lookup, False))
        else:
            missing.append(s)

    if missing:
        print(f"NOTE: {len(missing)} symbols not in top TBDs (sample): {missing[:15]}")

    dylibs: list[Path] = []
    items = sorted(by_lib.items(), key=lambda kv: (0 if "libSystem" in kv[0] else 1, kv[0]))
    for idx, (inst, syms) in enumerate(items):
        seen_s = {s: is_data for s, is_data in syms}
        stem = Path(inst).name.replace(".dylib", "")
        s_file = out_dir / f"stub_{idx}_{stem}.S"
        o_file = out_dir / f"stub_{idx}_{stem}.o"
        d_file = out_dir / f"stub_{idx}_{stem}.dylib"
        lines = []
        for s, is_data in sorted(seen_s.items()):
            q = f'"{s}"' if any(c in s for c in "$.@+-") else s
            if is_data:
                lines += [".data", ".p2align 3", f".globl {q}", f"{q}:", ".quad 0"]
            else:
                lines += [".text", ".p2align 2", f".globl {q}", f"{q}:", "ret"]
        s_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        subprocess.run([clang, "-target", "arm64e-apple-macos26.1", "-c", str(s_file), "-o", str(o_file)], check=True)
        subprocess.run([
            ld64_lld, "-dylib", "-arch", "arm64e",
            "-platform_version", "macos", "26.1.0", "26.1",
            "-install_name", inst,
            "-compatibility_version", "1.0.0",
            "-current_version", "1.0.0",
            str(o_file),
            "-o", str(d_file),
        ], check=True)
        raw_d = bytearray(d_file.read_bytes())
        assert struct.unpack_from("<II", raw_d, 0) == (0xfeedfacf, 0x0100000c)
        struct.pack_into("<I", raw_d, 8, 0x80000002)
        d_file.write_bytes(bytes(raw_d))
        dylibs.append(d_file)
        print(f"  STUB {inst} ({len(seen_s)} symbols)")
    return dylibs
