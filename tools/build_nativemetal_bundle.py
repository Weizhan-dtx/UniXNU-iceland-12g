#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Cross-compile NativeAdrenoMetal.bundle for macOS 27.3 arm64e on Linux/WSL2.

Pure source script (zero binaries included). Parameterized via CLI flags and env vars.
Requires local NativeMetal checkout, UniXNU scripts/rust-pac-rewrite.py, Mesa IR3 static libs,
MacOSX26.1.sdk, Rust (aarch64-apple-darwin target), and the Linux cross toolchain.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import uuid
import zlib
from pathlib import Path

PM4_SOURCES = (
    "src/ib_writer.cpp",
    "src/emitter.cpp",
    "src/sysmem_3d.cpp",
    "src/gmem_a740.cpp",
    "src/ubwc_a740.cpp",
    "src/descriptors_a740.cpp",
)
AIR_SOURCES = (
    "mtlb_parser.cpp",
    "bitcode_reader.cpp",
    "air_metadata.cpp",
    "air_to_nir.cpp",
    "ir3_pipeline.cpp",
    "air_to_nir_cabi.cpp",
    "air_cache.cpp",
)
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
PAC_RENAMES = {
    "_pthread_create": "_nmb_pac_pthread_create",
    "__tlv_atexit": "_nmb_pac_tlv_atexit",
    "_atexit": "_nmb_pac_atexit",
    "___cxa_atexit": "_nmb_pac_cxa_atexit",
    "__dyld_register_func_for_add_image": "_nmb_pac_dyld_register_func_for_add_image",
    "__Unwind_Backtrace": "_nmb_pac_Unwind_Backtrace",
    "_dlsym": "_nmb_pac_dlsym",
}


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd[:8]), "..." if len(cmd) > 8 else "", flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def parse_macho_code_limit(data: bytes):
    magic, _, _, _, ncmds, _, _, _ = struct.unpack_from("<8I", data, 0)
    assert magic == 0xfeedfacf, f"Not 64-bit Mach-O: {magic:#x}"
    at = 32
    linkedit_end = len(data)
    text_offset = text_size = sig_off = sig_doff = sig_dsz = 0
    for _ in range(ncmds):
        cmd, sz = struct.unpack_from("<II", data, at)
        if cmd == 0x19:
            name = data[at + 8:at + 24].rstrip(b"\0")
            _, _, fileoff, filesize = struct.unpack_from("<4Q", data, at + 24)
            if name == b"__TEXT":
                text_offset, text_size = fileoff, filesize
            elif name == b"__LINKEDIT":
                linkedit_end = fileoff + filesize
        elif cmd == 0x1d:
            sig_off = at
            sig_doff, sig_dsz = struct.unpack_from("<II", data, at + 8)
        at += sz
    return (sig_doff if sig_off else linkedit_end), text_offset, text_size, sig_off, sig_doff, sig_dsz


def build_code_resources(contents_dir: Path) -> bytes:
    files_v1, files_v2 = {}, {}
    for p in sorted(contents_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(contents_dir).as_posix()
        if rel.startswith("MacOS/") or rel.startswith("_CodeSignature/") or rel == "Info.plist":
            continue
        raw = p.read_bytes()
        files_v1[rel] = hashlib.sha1(raw).digest()
        files_v2[rel] = {"hash": hashlib.sha1(raw).digest(), "hash2": hashlib.sha256(raw).digest()}
    return plistlib.dumps({
        "files": files_v1,
        "files2": files_v2,
        "rules": {"^Resources/": True, r"^Resources/.*\.lproj/": {"optional": True, "weight": 1000.0}},
        "rules2": {
            "^.*": True,
            r"^Info\.plist$": {"omit": True, "weight": 20.0},
            "^_CodeSignature/": {"omit": True, "weight": 20.0},
            "^MacOS/": {"omit": True, "weight": 20.0},
        },
    }, fmt=plistlib.FMT_XML)


def build_superblob(exe_bytes: bytes, code_limit: int, text_off: int, text_sz: int,
                    identifier: str, info_plist: bytes, code_resources: bytes) -> tuple[bytes, bytes]:
    page_shift = 12
    page_size = 1 << page_shift
    n_code_slots = (code_limit + page_size - 1) // page_size
    n_special_slots = 3
    req_blob = struct.pack(">III", 0xfade0c01, 12, 0)
    cms_blob = struct.pack(">II", 0xfade0b01, 8)
    special_hashes = [
        hashlib.sha256(code_resources).digest(),
        hashlib.sha256(req_blob).digest(),
        hashlib.sha256(info_plist).digest(),
    ]
    code_hashes = [
        hashlib.sha256(exe_bytes[i * page_size:min((i + 1) * page_size, code_limit)]).digest()
        for i in range(n_code_slots)
    ]
    ident_bytes = identifier.encode("utf-8") + b"\x00"
    hdr_len = 88
    ident_off = hdr_len
    hash_off = ident_off + len(ident_bytes) + n_special_slots * 32
    cd_body = ident_bytes + b"".join(special_hashes) + b"".join(code_hashes)
    cd_hdr = struct.pack(
        ">IIIIIIIII" "BBBB" "IIII" "QQQQ",
        0xfade0c02, hdr_len + len(cd_body), 0x20400, 0x2,
        hash_off, ident_off, n_special_slots, n_code_slots, code_limit,
        32, 2, 0, page_shift, 0, 0, 0, 0, 0, text_off, text_sz, 0,
    )
    cd_blob = cd_hdr + cd_body
    cdhash = hashlib.sha256(cd_blob).digest()[:20]
    off0 = 12 + 3 * 8
    off1 = off0 + len(cd_blob)
    off2 = off1 + len(req_blob)
    sb = struct.pack(">III", 0xfade0cc0, off2 + len(cms_blob), 3)
    sb += struct.pack(">II", 0x0, off0) + struct.pack(">II", 0x2, off1) + struct.pack(">II", 0x10000, off2)
    return sb + cd_blob + req_blob + cms_blob, cdhash


def sign_bundle_4k(bundle_dir: Path, exe_path: Path, identifier: str, codesign_alloc: str) -> bytes:
    contents = bundle_dir / "Contents"
    info_plist = (contents / "Info.plist").read_bytes()
    code_res = build_code_resources(contents)
    cs_dir = contents / "_CodeSignature"
    cs_dir.mkdir(parents=True, exist_ok=True)
    (cs_dir / "CodeResources").write_bytes(code_res)

    raw0 = exe_path.read_bytes()
    code_limit0, text_off, text_sz, _, _, _ = parse_macho_code_limit(raw0)
    est_sb, _ = build_superblob(raw0, (code_limit0 + 15) & ~15, text_off, text_sz, identifier, info_plist, code_res)
    alloc_sz = ((len(est_sb) + 4095) // 4096) * 4096

    tmp_exe = exe_path.with_suffix(".alloc")
    run([codesign_alloc, "-i", exe_path, "-a", "arm64e", str(alloc_sz), "-o", tmp_exe])
    raw1 = bytearray(tmp_exe.read_bytes())
    tmp_exe.unlink()

    code_limit1, text_off1, text_sz1, sig_off, sig_doff, sig_dsz = parse_macho_code_limit(bytes(raw1))
    assert sig_off != 0 and sig_dsz >= len(est_sb)
    sb, cdhash = build_superblob(bytes(raw1), code_limit1, text_off1, text_sz1, identifier, info_plist, code_res)
    assert len(sb) <= sig_dsz
    raw1[sig_doff:sig_doff + len(sb)] = sb
    raw1[sig_doff + len(sb):sig_doff + sig_dsz] = b"\x00" * (sig_dsz - len(sb))
    exe_path.write_bytes(bytes(raw1))
    return cdhash


def append_ngpuadd2(base_addon: Path, extra_files: list[tuple[str, int, bytes]], out_path: Path):
    files = []
    if base_addon.is_file():
        d = base_addon.read_bytes()
        magic, cnt, _, _ = struct.unpack_from("<8sIIQ", d, 0)
        assert magic == b"NGPUADD2"
        o = 24
        for _ in range(cnt):
            pl, mode, _, csz = struct.unpack_from("<IIQQ", d, o)
            o += 24
            p = d[o:o + pl].rstrip(b"\0").decode()
            o += (pl + 7) & ~7
            data = zlib.decompress(d[o:o + csz])
            o += (csz + 7) & ~7
            files.append((p, mode, data))
    extra_names = {n for n, _, _ in extra_files}
    files = [f for f in files if f[0] not in extra_names] + extra_files
    body = b""
    for name, mode, data in files:
        enc = name.encode() + b"\0"
        assert len(enc) <= 160, f"Path too long: {name}"
        packed = zlib.compress(data, 9)
        body += struct.pack("<IIQQ", len(enc), mode, len(data), len(packed)) + enc + bytes(-len(enc) % 8) + packed + bytes(-len(packed) % 8)
    out_path.write_bytes(b"NGPUADD2" + struct.pack("<IIQ", len(files), 0, 24 + len(body)) + body)


def append_owner_trust(base_trust: Path, new_cdhashes: list[bytes], out_path: Path):
    d = base_trust.read_bytes()
    count = struct.unpack_from("<I", d, 0)[0]
    offsets = struct.unpack_from(f"<{count}I", d, 4)
    modules = [d[offsets[i]:offsets[i + 1] if i + 1 < count else len(d)] for i in range(count)]
    ver, _, entries = struct.unpack_from("<I16sI", modules[0], 0)
    assert ver == 2
    if entries < 500:
        existing = [modules[0][24 + 24 * i:24 + 24 * i + 20] for i in range(entries)]
        all_hashes = sorted(set(existing) | set(new_cdhashes))
        ident = uuid.uuid5(uuid.NAMESPACE_URL, "org.unixnu.iceland.nativemetal:" + "".join(h.hex() for h in all_hashes))
        modules[0] = struct.pack("<I16sI", 2, ident.bytes, len(all_hashes)) + b"".join(h + bytes([2, 0, 0, 0]) for h in all_hashes)
    else:
        all_hashes = sorted(set(new_cdhashes))
        ident = uuid.uuid5(uuid.NAMESPACE_URL, "org.unixnu.iceland.nativemetal:" + "".join(h.hex() for h in all_hashes))
        modules.append(struct.pack("<I16sI", 2, ident.bytes, len(all_hashes)) + b"".join(h + bytes([2, 0, 0, 0]) for h in all_hashes))
    cursor, starts = 4 + 4 * len(modules), []
    for m in modules:
        starts.append(cursor)
        cursor += len(m)
    out_path.write_bytes(struct.pack(f"<{len(modules) + 1}I", len(modules), *starts) + b"".join(modules))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--nm-root", required=True, type=Path, help="NativeMetal checkout root")
    ap.add_argument("--unixnu-root", required=True, type=Path, help="UniXNU checkout containing scripts/rust-pac-rewrite.py")
    ap.add_argument("--mesa-src", required=True, type=Path, help="Mesa source root")
    ap.add_argument("--mesa-build", required=True, type=Path, help="arm64e Mesa static library build dir")
    ap.add_argument("--out", required=True, type=Path, help="Output directory")
    ap.add_argument("--runtime-dir", type=Path, default=None, help="Optional runtime dir holding boot-shims.bin / owner-trust.bundle")
    ap.add_argument("--toolchain", type=Path, default=Path(os.environ.get("UNIXNU_TOOLCHAIN", "/opt/unixnu-linux")))
    ap.add_argument("--sdk", type=Path, default=Path(os.environ["ICELAND_MACOS_SDK"]) if os.environ.get("ICELAND_MACOS_SDK") else None)
    ap.add_argument("--cargo", default=shutil.which("cargo") or str(Path.home() / ".cargo/bin/cargo"))
    ap.add_argument("--objcopy", default=shutil.which("llvm-objcopy") or shutil.which("llvm-objcopy-18") or "llvm-objcopy")
    ap.add_argument("--ar", default=shutil.which("llvm-ar") or shutil.which("llvm-ar-18") or "llvm-ar")
    ap.add_argument("--ld64-lld", default=None, help="Path to ld64.lld for .tbd stub dylibs")
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()

    if args.sdk is None:
        ap.error("--sdk or ICELAND_MACOS_SDK is required")

    tc = args.toolchain.expanduser().resolve()
    sdk = args.sdk.expanduser().resolve()
    nm_root = args.nm_root.expanduser().resolve()
    unixnu_root = args.unixnu_root.expanduser().resolve()
    mesa_src = args.mesa_src.expanduser().resolve()
    mesa_bld = args.mesa_build.expanduser().resolve()
    out = args.out.expanduser().resolve()

    clang = str(tc / "llvm/bin/clang")
    clangxx = str(tc / "llvm/bin/clang++")
    clt_bin = tc / "CommandLineTools/usr/bin"
    ld_path = str(clt_bin / "ld")
    strip_bin = str(clt_bin / "strip")
    otool_bin = str(clt_bin / "otool")
    nm_bin = str(clt_bin / "nm")
    codesign_alloc = str(clt_bin / "codesign_allocate")

    out.mkdir(parents=True, exist_ok=True)
    obj_dir = out / "obj"
    obj_dir.mkdir(exist_ok=True)

    rust_target_dir = out / "cargo-target"
    env = os.environ.copy()
    env["PATH"] = f"{Path(args.cargo).parent}:{tc / 'llvm/bin'}:{clt_bin}:{env.get('PATH', '')}"
    env["CARGO_TARGET_DIR"] = str(rust_target_dir)
    env["CC_aarch64_apple_darwin"] = clang
    env["CFLAGS_aarch64_apple_darwin"] = f"-target aarch64-apple-macos26.1 -isysroot {sdk}"
    env["AR_aarch64_apple_darwin"] = args.ar
    env["RUSTFLAGS"] = "-C llvm-args=-aarch64-min-jump-table-entries=100000"
    run([args.cargo, "build", "--manifest-path", nm_root / "Cargo.toml",
         "-p", "native-metal-v2-ffi", "--target", "aarch64-apple-darwin", "--release"], env=env)

    ffi_a = rust_target_dir / "aarch64-apple-darwin/release/libnative_metal_v2_ffi.a"
    pac_ffi_a = out / "libnative_metal_v2_ffi_pac.a"
    run([args.objcopy, *[f"--redefine-sym={a}={b}" for a, b in PAC_RENAMES.items()], ffi_a, pac_ffi_a])

    ar_raw = bytearray(pac_ffi_a.read_bytes())
    assert ar_raw[:8] == b"!<arch>\n"
    pos = 8
    while pos + 60 <= len(ar_raw):
        hdr = ar_raw[pos:pos + 60]
        name_field = hdr[:16].decode("ascii", errors="replace").strip()
        size = int(hdr[48:58].decode("ascii").strip())
        data_start = pos + 60
        m_off = data_start + (int(name_field[3:]) if name_field.startswith("#1/") else 0)
        if m_off + 12 <= data_start + size and struct.unpack_from("<II", ar_raw, m_off) == (0xfeedfacf, 0x0100000c):
            struct.pack_into("<I", ar_raw, m_off + 8, 0x80000002)
        pos = data_start + size + (size & 1)
    pac_ffi_a.write_bytes(bytes(ar_raw))

    common = ["-target", "arm64e-apple-macos26.1", "-isysroot", str(sdk), "-O2", "-g",
              "-fstack-protector-strong", f"-B{clt_bin}", "-Qunused-arguments"]
    pm4_dir = nm_root / "cpp/pm4-a740"
    air_dir = nm_root / "cpp/air-to-nir"
    objc_dir = nm_root / "objc/NativeAdrenoMetalV2"

    boundary_o = obj_dir / "RustPacBoundary.o"
    if not boundary_o.is_file():
        run([clang, *common, "-std=c11", "-Wall", "-Wextra", "-Werror",
             "-c", objc_dir / "RustPacBoundary.c", "-o", boundary_o])

    pm4_flags = [clangxx, *common, "-std=c++20", "-DNDEBUG", "-Wall", "-Wextra", "-Wno-missing-field-initializers",
                 f"-I{nm_root / 'schema/include'}", f"-I{pm4_dir / 'include'}",
                 f"-I{pm4_dir / 'third_party/mesa-registers/generated'}"]
    air_flags = [clangxx, *common, "-std=c++20", "-Wall", "-Wextra", "-Wno-unused-parameter",
                 "-DHAVE_FUNC_ATTRIBUTE_PACKED=1", "-DNM_AIR_HAS_MESA=1", "-DNDEBUG",
                 "-DUTIL_ARCH_LITTLE_ENDIAN=1", "-DUTIL_ARCH_BIG_ENDIAN=0",
                 "-DHAVE_PTHREAD=1", "-DHAVE_TIMESPEC_GET=1", "-DHAVE_STRUCT_TIMESPEC=1",
                 f"-I{air_dir / 'include'}", f"-I{air_dir / 'src'}"]
    for sub in ("include", "src", "src/compiler", "src/compiler/nir", "src/freedreno", "src/freedreno/common", "src/freedreno/ir3"):
        air_flags += ["-isystem", str(mesa_src / sub)]
    for sub in ("src", "src/compiler", "src/compiler/nir", "src/freedreno/ir3", "src/freedreno/isa"):
        air_flags += ["-isystem", str(mesa_bld / sub)]
    objc_flags = [clangxx, *common, "-std=c++20", "-DNDEBUG", "-fobjc-arc",
                  "-Wall", "-Wextra", "-Wno-deprecated-declarations", "-Wno-missing-field-initializers",
                  "-DMTLForwardProgressUsage=NSUInteger",
                  f"-I{nm_root / 'schema/include'}", f"-I{pm4_dir / 'include'}",
                  f"-I{pm4_dir / 'third_party/mesa-registers/generated'}",
                  f"-I{air_dir / 'include'}", f"-I{objc_dir}",
                  f"-F{sdk}/System/Library/PrivateFrameworks"]

    def stale(src: Path, dst: Path, extra_mtime: float = 0.0) -> bool:
        return (not dst.is_file()) or (max(src.stat().st_mtime, extra_mtime) > dst.stat().st_mtime)

    pm4_hdr_mtime = max((h.stat().st_mtime for h in (pm4_dir / "include").rglob("*.h*")), default=0.0)
    air_hdr_mtime = max((h.stat().st_mtime for h in (air_dir / "include").rglob("*.h*")), default=0.0)
    objs = [boundary_o]
    tasks = []
    for src_rel in PM4_SOURCES:
        src = pm4_dir / src_rel
        dst = obj_dir / ("pm4_" + Path(src_rel).stem + ".o")
        objs.append(dst)
        if stale(src, dst, pm4_hdr_mtime):
            tasks.append(pm4_flags + ["-c", str(src), "-o", str(dst)])
    for src_name in AIR_SOURCES:
        src = air_dir / "src" / src_name
        dst = obj_dir / ("air_" + Path(src_name).stem + ".o")
        objs.append(dst)
        if stale(src, dst, air_hdr_mtime):
            tasks.append(air_flags + ["-c", str(src), "-o", str(dst)])
    objc_src = objc_dir / "NativeAdrenoMetalV2.mm"
    objc_o = obj_dir / "NativeAdrenoMetalV2.o"
    objs.append(objc_o)
    if stale(objc_src, objc_o, max(pm4_hdr_mtime, air_hdr_mtime)):
        tasks.append(objc_flags + ["-c", str(objc_src), "-o", str(objc_o)])
    if tasks:
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            list(pool.map(run, tasks))

    bundle = out / "NativeAdrenoMetal.bundle"
    if bundle.exists():
        shutil.rmtree(bundle)
    macos_dir = bundle / "Contents/MacOS"
    (bundle / "Contents/Resources").mkdir(parents=True)
    macos_dir.mkdir(parents=True, exist_ok=True)
    exe = macos_dir / "NativeAdrenoMetal"
    link_map = out / "NativeAdrenoMetal.map"

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import tbd_to_stub_dylibs
    mesa_lib_paths = [mesa_bld / lib for lib in MESA_LIBS]
    stub_dylibs = tbd_to_stub_dylibs.build_stubs_for_inputs(
        [*objs, pac_ffi_a, *mesa_lib_paths],
        out / "tbd-stubs",
        sdk=sdk, clang=clang, nm=nm_bin, ld64_lld=args.ld64_lld,
    )
    run([ld_path, "-arch", "arm64e", "-bundle", "-platform_version", "macos", "26.1.0", "26.1",
         *objs, pac_ffi_a, *mesa_lib_paths, *stub_dylibs, "-map", link_map, "-dead_strip", "-o", exe])
    run([sys.executable, unixnu_root / "scripts/rust-pac-rewrite.py", exe, link_map, "libnative_metal_v2_ffi_pac.a"])
    run([strip_bin, "-x", exe])

    otool_out = subprocess.check_output([otool_bin, "-L", str(exe)], text=True)
    for forbidden in ("vulkan", "freedreno", "turnip", "LLVM", "m2v"):
        assert forbidden.lower() not in otool_out.lower(), f"Forbidden dependency: {forbidden}"

    (bundle / "Contents/Info.plist").write_bytes(plistlib.dumps({
        "CFBundleDevelopmentRegion": "en",
        "CFBundleExecutable": "NativeAdrenoMetal",
        "CFBundleIdentifier": "org.unixnu.NativeAdrenoMetal",
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": "NativeAdrenoMetal",
        "CFBundlePackageType": "BNDL",
        "CFBundleShortVersionString": "2.0",
        "CFBundleVersion": "1",
        "LSMinimumSystemVersion": "26.0",
        "NSPrincipalClass": "NativeAdrenoMetalDevice",
    }, fmt=plistlib.FMT_XML))

    cdhash = sign_bundle_4k(bundle, exe, "org.unixnu.NativeAdrenoMetal", codesign_alloc)
    (out / "NativeAdrenoMetal.cdhash").write_text(cdhash.hex() + "\n", encoding="utf-8")
    print(f"SIGNED NativeAdrenoMetal.bundle CDHash={cdhash.hex()} exe={exe.stat().st_size} B")

    if args.runtime_dir is not None:
        rt = args.runtime_dir.expanduser().resolve()
        extra_files = []
        for p in sorted(bundle.rglob("*")):
            if p.is_file():
                rel = "GPUBundles/NativeAdrenoMetal.bundle/" + p.relative_to(bundle).as_posix()
                extra_files.append((rel, 0o755 if p.name == "NativeAdrenoMetal" else 0o644, p.read_bytes()))
        extra_files.append(("GPUBundles/NativeAdrenoMetal.publish", 0o644, b"1\n"))
        append_ngpuadd2(rt / "boot-shims.bin", extra_files, rt / "boot-shims-nativemetal.bin")
        append_owner_trust(rt / "owner-trust.bundle", [cdhash], rt / "owner-trust-nativemetal.bundle")
        print(f"PACKED addon and owner trust into {rt}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
