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

    link = ["-target", "arm64e-apple-macos27.0", "-isysroot", sdk, "-fuse-ld=lld", f"-B{ldbin}", f"-B{clt_bin}"]
    flags = ["-O2", "-g", "-Wall", "-MMD", "-Werror=implicit-function-declaration",
             "-I" + str(module / "include"), "-I" + str(module / "userspace"),
             "-I" + str(module / "out/wpa-src/wpa_supplicant")] + link[:4]
    command = ["make", f"-j{args.jobs}", "wpa_supplicant", "V=1", f"CC={compiler}",
               f"BUILDDIR={bdir}", f"LDO={compiler}", f"EXTRA_CFLAGS={shlex.join(flags)}", f"LDFLAGS={shlex.join(link)}"]
    (module / "out/wpa-src/wpa_supplicant/wpa_supplicant").unlink(missing_ok=True)
    env = dict(os.environ)
    env["PATH"] = f"{ldbin}:{clt_bin}:{llvm_bin}:" + env.get("PATH", "")
    env["COMPILER_PATH"] = f"{clt_bin}:{ldbin}:" + env.get("COMPILER_PATH", "")
    log_path = bdir / "build.log"
    bdir.mkdir(exist_ok=True)
    with log_path.open("w") as logf:
        res = subprocess.run(command, cwd=str(wpa_out), stdout=logf, stderr=subprocess.STDOUT, env=env)
    if res.returncode != 0:
        lines = log_path.read_text(errors="replace").splitlines()
        errs = [l for l in lines if "error" in l.lower() or "undefined" in l.lower() or "ld:" in l.lower() or "not found" in l.lower()]
        print("\n".join((errs[-80:] or lines[-80:])), flush=True)
        raise SystemExit(f"supplicant make failed rc={res.returncode}")

    bin_path = wpa_out / "wpa_supplicant"
    if not bin_path.is_file():
        import struct
        cands = [p for p in bdir.rglob("wpa_supplicant") if p.is_file() and p.stat().st_size > 100000 and struct.unpack_from("<I", p.read_bytes(), 0)[0] == 0xfeedfacf]
        assert cands, "wpa_supplicant binary not found after make"
        bin_path = cands[0]
    signed_bin = out_dir / "unixnu-wpa_supplicant"
    cdhash_file = out_dir / "unixnu-wpa_supplicant.cdhash"
    subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).resolve().parent / "sign_macho_exe.py"),
                    "--exe", str(bin_path), "--out", str(signed_bin),
                    "--identifier", "org.unixnu.wifi.supplicant",
                    "--toolchain", str(toolchain), "--cdhash-out", str(cdhash_file)], check=True, env=env)
    print(f"SUPPLICANT_READY bin={signed_bin} cdhash={cdhash_file.read_text().strip()}", flush=True)


if __name__ == "__main__":
    main()
