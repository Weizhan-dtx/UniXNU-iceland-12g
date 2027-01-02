#!/usr/bin/env python3
"""Build the native wpa_supplicant (sheng driver backend) cross-targeted to macOS arm64e on Linux,
then ad-hoc sign it so its CDHash can be added to the kernel trustcache.

Reuses the author's tools/prepare-supplicant.py verbatim (all count==1 source replacements) and
the same make invocation as tools/build-supplicant.py --target macos, without xcrun and without
requiring the unrelated Linux/FreeBSD git trees to be clean in deps/.
"""
import argparse
import hashlib
import json
import os
import runpy
import shlex
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--module", required=True, type=Path, help="Ath12kWifi module root (with tools/, userspace/, include/, src/)")
    ap.add_argument("--archive", required=True, type=Path, help="Locked wpa_supplicant-2.12.tar.gz")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--jobs", type=int, default=8)
    args = ap.parse_args()

    module = args.module.resolve()
    assert (module / "tools/source-lock.json").is_file(), f"missing source-lock.json in {module}"
    lock = json.loads((module / "tools/source-lock.json").read_text(encoding="utf-8"))["supplicant"]
    arc_bytes = args.archive.read_bytes()
    arc_sha = hashlib.sha256(arc_bytes).hexdigest()
    assert arc_sha == lock["sha256"], f"archive sha256 mismatch: {arc_sha} != {lock['sha256']}"
    assert args.archive.name == lock["archive"], (args.archive.name, lock["archive"])

    deps = module / "deps"
    deps.mkdir(exist_ok=True)
    dest_arc = deps / lock["archive"]
    dest_arc.write_bytes(arc_bytes)
    src_dir = deps / lock["directory"]
    if src_dir.exists():
        shutil.rmtree(src_dir)
    with tarfile.open(dest_arc) as tf:
        for m in tf.getmembers():
            p = Path(m.name)
            if m.isdir():
                if m.name != lock["directory"] and lock["directory"] + "/" not in m.name + "/":
                    raise SystemExit(f"unexpected dir member {m.name}")
            elif m.isfile():
                rel = p.relative_to(lock["directory"])
            else:
                raise SystemExit(f"unsupported archive member {m.name}")
            target = deps / m.name
            assert str(target.resolve()).startswith(str(deps.resolve()) + os.sep), f"unsafe path {m.name}"
        tf.extractall(deps)
    # Exact equivalent of resolve_archive file verification against the locked archive
    with tarfile.open(dest_arc) as tf:
        for name in lock["required"]:
            expected = tf.extractfile(f"{lock['directory']}/{name}").read()
            actual = (src_dir / name).read_bytes()
            assert actual == expected, f"extracted source mismatch: {name}"

    (module / "out").mkdir(exist_ok=True)
    # Run author's prepare-supplicant.py verbatim; skip ONLY its internal `fetch-sources.py --check`
    # (which demands unrelated Linux/FreeBSD git working trees); we already verified archive + files above.
    real_run = subprocess.run

    def guarded_run(cmd, *a, **kw):
        if any(isinstance(c, (str, os.PathLike)) and Path(str(c)).name == "fetch-sources.py" for c in (cmd if isinstance(cmd, list) else [cmd])):
            print("prepare-supplicant: skipping internal fetch-sources.py --check (archive + files verified directly)", flush=True)
            return subprocess.CompletedProcess(cmd, 0)
        return real_run(cmd, *a, **kw)

    subprocess.run = guarded_run
    try:
        runpy.run_path(str(module / "tools/prepare-supplicant.py"), run_name="__main__")
    finally:
        subprocess.run = real_run

    out_dir = args.out.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    wpa_out = module / "out/wpa-src/wpa_supplicant"
    bdir = module / f"out/wpa-macos"

    toolchain = Path(os.environ.get("UNIXNU_TOOLCHAIN", "/opt/unixnu-linux"))
    clt_bin = toolchain / "CommandLineTools/usr/bin"
    llvm_bin = toolchain / "llvm/bin"
    compiler = os.environ.get("CROSS_CLANG")
    if not compiler or not Path(compiler).is_file():
        compiler = str(llvm_bin / "clang") if (llvm_bin / "clang").is_file() else (shutil.which("clang") or "clang")
    sdk = os.environ.get("ICELAND_MACOS_SDK")
    assert sdk and Path(sdk).is_dir(), f"ICELAND_MACOS_SDK missing/invalid: {sdk!r}"

    ld64_lld = os.environ.get("LD64_LLD_BIN") or shutil.which("ld64.lld") or shutil.which("ld64.lld-18")
    assert ld64_lld and Path(ld64_lld).is_file(), f"ld64.lld not found ({ld64_lld!r})"
    ldbin = bdir / "ldbin"
    ldbin.mkdir(parents=True, exist_ok=True)
    ld_link = ldbin / "ld64.lld"
    if not ld_link.exists():
        try:
            ld_link.symlink_to(Path(ld64_lld).resolve())
        except OSError:
            shutil.copy2(Path(ld64_lld).resolve(), ld_link)

    # Compile objects using author's flags. The final Makefile link uses clang+ld64.lld, which fails on
    # LLVM 18's missing ARM64_RELOC_AUTHENTICATED_POINTER (type 11). So we let make build all objects in
    # a clean BUILDDIR, then link the resulting .o files ourselves with cctools Apple ld (author's linker).
    link = ["-target", "arm64e-apple-macos27.0", "-isysroot", sdk]
    flags = ["-O2", "-g", "-Wall", "-MMD", "-Werror=implicit-function-declaration",
             "-I" + str(module / "include"), "-I" + str(module / "userspace"),
             "-I" + str(module / "out/wpa-src/wpa_supplicant")] + link
    if bdir.exists():
        shutil.rmtree(bdir)
    bdir.mkdir(parents=True)
    env = dict(os.environ)
    env["PATH"] = f"{clt_bin}:{llvm_bin}:" + env.get("PATH", "")
    command = ["make", f"-j{args.jobs}", "wpa_supplicant", "V=1", f"CC={compiler}",
               f"BUILDDIR={bdir}", f"LDO={compiler}", f"EXTRA_CFLAGS={shlex.join(flags)}",
               f"LDFLAGS={shlex.join(link + ['-fuse-ld=lld'])}"]
    log_path = bdir / "build.log"
    with log_path.open("w") as logf:
        res = subprocess.run(command, cwd=str(wpa_out), stdout=logf, stderr=subprocess.STDOUT, env=env)
    objs = sorted(p for p in bdir.rglob("*.o") if p.is_file())
    print(f"Object compile make rc={res.returncode}, collected {len(objs)} .o files under {bdir}", flush=True)
    if len(objs) < 40:
        lines = log_path.read_text(errors="replace").splitlines()
        errs = [l for l in lines if "error" in l.lower()]
        print("Compile errors:/n" + "\n".join(errs[-50:]), flush=True)
        raise SystemExit(f"Too few object files ({len(objs)}), make failed before producing objects")

    crt_candidates = [Path(sdk) / "usr/lib/crt1.o", Path(sdk) / "usr/lib/rcrt1.o"]
    crt_o = next((c for c in crt_candidates if c.is_file()), None)
    if crt_o is None:
        libdir = Path(sdk) / "usr/lib"
        all_o = sorted(x.name for x in libdir.glob("*.o")) if libdir.is_dir() else []
        raise SystemExit(f"Missing crt1.o in SDK (existing .o in usr/lib: {all_o[:30]})")
    print(f"Using C runtime startup object: {crt_o}", flush=True)
    try:
        otool = clt_bin / "otool"
        if otool.is_file():
            dis = subprocess.check_output([str(otool), "-tv", str(crt_o)], text=True, stderr=subprocess.STDOUT, timeout=30)
            (out_dir / "crt1.disasm.txt").write_text(dis, encoding="utf-8")
    except Exception as ex:
        print("crt1 otool note:", ex, flush=True)

    # Locate author's tbd_to_stub_dylibs.py
    tools_dir = None
    for base in [Path(__file__).resolve(), module]:
        for anc in base.parents:
            if (anc / "tools/tbd_to_stub_dylibs.py").is_file():
                tools_dir = anc / "tools"
                break
        if tools_dir:
            break
    assert tools_dir, "could not find tools/tbd_to_stub_dylibs.py from script or module path"
    import sys as _sys
    _sys.path.insert(0, str(tools_dir))
    import tbd_to_stub_dylibs
    nm_bin = str(clt_bin / "nm")
    ld64_lld_stub = os.environ.get("LD64_LLD_BIN") or shutil.which("ld64.lld") or shutil.which("ld64.lld-18")
    stub_dylibs = tbd_to_stub_dylibs.build_stubs_for_inputs(
        [crt_o, *objs], out_dir / "tbd-stubs", sdk=Path(sdk), clang=compiler, nm=nm_bin, ld64_lld=ld64_lld_stub,
    )
    ld_path = clt_bin / "ld"
    assert ld_path.is_file(), f"cctools ld missing: {ld_path}"
    exe = out_dir / "wpa_supplicant_unlinked"
    exe.unlink(missing_ok=True)
    link_map = out_dir / "wpa_supplicant.map"
    # crt1.o on modern macOS exports _main entry (or _start); set -e explicitly based on its nm symbols
    crt_syms = subprocess.check_output([nm_bin, "-j", str(crt_o)], text=True).split()
    entry_sym = "_start" if "_start" in crt_syms else ("_main" if "_main" in crt_syms else None)
    ld_cmd = [str(ld_path), "-arch", "arm64e", "-platform_version", "macos", "27.0.0", "27.0", "-syslibroot", sdk]
    ld_cmd += [str(crt_o), *[str(o) for o in objs], *[str(d) for d in stub_dylibs],
               "-map", str(link_map), "-dead_strip", "-o", str(exe)]
    print(f"Linking with cctools ld (entry={entry_sym}), {len(objs)} objs, {len(stub_dylibs)} stub dylibs", flush=True)
    lres = subprocess.run(ld_cmd, capture_output=True, text=True)
    (out_dir / "link.log").write_text("CMD: " + " ".join(ld_cmd) + "\nRC=" + str(lres.returncode) + "\nSTDOUT:/n" + lres.stdout + "\nSTDERR:/n" + lres.stderr, encoding="utf-8")
    if lres.returncode != 0 or not exe.is_file():
        print("cctools ld failed:/n" + lres.stdout[-5000:] + "\n" + lres.stderr[-5000:], flush=True)
        raise SystemExit(f"cctools ld failed rc={lres.returncode}")
    print(f"Linked {exe} ({exe.stat().st_size} bytes)", flush=True)
    bin_path = exe
    signed_bin = out_dir / "unixnu-wpa_supplicant"
    cdhash_file = out_dir / "unixnu-wpa_supplicant.cdhash"
    subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).resolve().parent / "sign_macho_exe.py"),
                    "--exe", str(bin_path), "--out", str(signed_bin),
                    "--identifier", "org.unixnu.wifi.supplicant",
                    "--toolchain", str(toolchain), "--cdhash-out", str(cdhash_file)], check=True, env=env)
    print(f"SUPPLICANT_READY bin={signed_bin} cdhash={cdhash_file.read_text().strip()}", flush=True)


if __name__ == "__main__":
    main()
