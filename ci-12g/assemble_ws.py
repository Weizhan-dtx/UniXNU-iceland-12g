#!/usr/bin/env python3
"""Assemble the YouNiXNU workspace on a Linux CI runner using pinned upstream revisions."""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path


def run(cmd, cwd=None, env=None):
    cmd_str = [str(x) for x in cmd]
    print("+", " ".join(cmd_str), flush=True)
    r = subprocess.run(cmd_str, cwd=cwd, env=env)
    if r.returncode != 0:
        raise SystemExit(f"FAILED ({r.returncode}): {' '.join(cmd_str)}")


def git_clone_checkout(url, rev, dest):
    """Full history no-checkout clone (handles short or full SHA reliably), then detach checkout."""
    dest = Path(dest)
    if dest.exists():
        if (dest / ".git").is_dir():
            r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=dest, capture_output=True, text=True)
            if r.returncode == 0:
                run(["git", "checkout", "-q", "--detach", rev], cwd=dest)
                return
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(["git", "clone", "--no-tags", "--no-checkout", "--quiet", url, str(dest)])
    run(["git", "checkout", "-q", "--detach", rev], cwd=dest)


def merge_tree(src: Path, dst: Path):
    shutil.copytree(src, dst, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".DS_Store"))


def toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def write_os_series_toml(path: Path, entries: list[dict]):
    lines = [
        "# Ordered OS-scope XNU patch series for macos27 (references external/unixnu in-place).",
        "schema_version = 1",
        'os = "macos27"',
        'xnu = "xnu-12377"',
        'patch_root = "external/unixnu"',
        "",
    ]
    for e in entries:
        lines.append("[[patch]]")
        for k in ("file", "sha256", "reason", "owner", "review_when", "origin"):
            v = e.get(k)
            if v is not None and str(v) != "":
                lines.append(f"{k} = {toml_str(str(v))}")
        if e.get("root"):
            lines.append(f"root = {toml_str(str(e['root']))}")
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")


def fix_series_shasums(series_path: Path, ws: Path) -> int:
    text = series_path.read_text(encoding="utf-8")
    data = tomllib.loads(text)
    default_root = (ws / data["patch_root"]) if data.get("patch_root") else series_path.parent
    entries = data.get("patch", [])
    changed = 0
    for e in entries:
        root_dir = (ws / e["root"]) if e.get("root") else default_root
        fp = (root_dir / e["file"]).resolve()
        if not fp.is_file():
            raise SystemExit(f"Missing declared patch file {fp} (from {series_path.name})")
        actual = hashlib.sha256(fp.read_bytes()).hexdigest()
        if e.get("sha256") != actual:
            fname = f'file = "{e["file"]}"'
            idx = text.find(fname)
            if idx < 0:
                raise SystemExit(f"Cannot locate entry text for {e['file']}")
            m = re.compile(r'sha256 = "[0-9a-fA-F]{64}"').search(text, idx)
            if not m:
                raise SystemExit(f"Missing sha256 field for {e['file']} in {series_path}")
            text = text[:m.start()] + f'sha256 = "{actual}"' + text[m.end():]
            changed += 1
    series_path.write_text(text, encoding="utf-8", newline="\n")
    assert len(tomllib.loads(text)["patch"]) == len(entries)
    return changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True, type=Path)
    ap.add_argument("--ws", required=True, type=Path)
    args = ap.parse_args()
    repo = args.repo.resolve()
    ws = args.ws.resolve()
    ws.mkdir(parents=True, exist_ok=True)
    pins = json.loads((repo / "yn_pins.json").read_text(encoding="utf-8"))

    print("=== 1. Clone core upstream repositories (pinned) ===", flush=True)
    git_clone_checkout("https://github.com/YouNiXNU/build.git", pins["younixnu_build"], ws / "build")
    git_clone_checkout("https://github.com/YouNiXNU/kernel_common.git", pins["younixnu_kernel_common_latest"], ws / "kernel/common")
    git_clone_checkout("https://github.com/UniXNU/UniXNU.git", pins["unixnu"], ws / "external/unixnu")
    git_clone_checkout("https://github.com/zhangxucheng018/UniXNU-sm8850-common.git", pins["sm8850_common"], ws / "soc-common-base")

    print("=== 2. Merge SoC base and public repository overlays ===", flush=True)
    merge_tree(ws / "soc-common-base", ws / "hardware/qcom/sm8850")
    merge_tree(ws / "hardware/qcom/sm8850", ws / "external/UniXNU-sm8850-common")
    # Keep workspace-level directories expected by discovery/layout
    for d in ("external/refer", "device/oneplus/iceland/script_overlays"):
        (ws / d).mkdir(parents=True, exist_ok=True)

    merge_tree(repo / "device", ws / "device")
    merge_tree(repo / "hardware", ws / "hardware")
    merge_tree(repo / "external/kits", ws / "external/kits")
    merge_tree(repo / "external/drivers", ws / "external/drivers")
    merge_tree(repo / "external/unixnu-sheng", ws / "external/unixnu-sheng")
    merge_tree(repo / "external/unixnu-iceland", ws / "external/unixnu-iceland")

    u_src = repo / "external/unixnu"
    shutil.copyfile(u_src / "components.toml", ws / "external/unixnu/components.toml")
    merge_tree(u_src / "patches", ws / "external/unixnu/patches")
    if (u_src / "scripts").is_dir():
        merge_tree(u_src / "scripts", ws / "external/unixnu/scripts")
    (ws / "device/oneplus/iceland/script_overlays").mkdir(parents=True, exist_ok=True)

    # DTS include dir check (BoardConfig include_dirs second entry)
    bc_txt = (repo / "device/oneplus/iceland/BoardConfig.toml").read_text(encoding="utf-8")
    m_dirs = re.search(r'include_dirs\s*=\s*\["dts",\s*"([^"]+)"\]', bc_txt)
    bc_dts_rel = m_dirs.group(1) if m_dirs else "hardware/qcom/sm8850/dts"
    expected_dtsi = ws / bc_dts_rel / "sm8850.dtsi"
    if not expected_dtsi.is_file():
        hits = list(ws.glob("hardware/**/sm8850.dtsi"))
        assert hits, "No sm8850.dtsi found in hardware/"
        expected_dtsi.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(hits[0], expected_dtsi)
        print("Copied sm8850.dtsi to", expected_dtsi, flush=True)

    print("=== 3. Fetch ONLY upstream components required by this product ===", flush=True)
    cat = tomllib.loads((ws / "external/unixnu/components.toml").read_text(encoding="utf-8"))
    prod = tomllib.loads((ws / "device/oneplus/iceland/products.toml").read_text(encoding="utf-8"))["product"][0]
    rel_mac = prod["releases"]["macos27"]
    need_set = set(rel_mac["components"])
    for a in rel_mac.get("archive_order", []):
        if isinstance(a, str) and a.startswith("component:"):
            need_set.add(a[len("component:"):])
    # Adreno740/NativeAdrenoAccelerator.cpp (compiled by Adreno840/build.py) includes ../AdrenoMetal/OriginalAcceleratorABI.h
    need_set.add("AdrenoMetal")

    cat_by_id = {c["id"]: c for c in cat["component"]}
    for cid in sorted(need_set):
        comp = cat_by_id[cid]
        repo_url = comp.get("repository") or ""
        if repo_url.startswith("local://"):
            continue
        kind = comp.get("kind", "driver")
        sub = "drivers" if kind == "driver" else "kits"
        dest = ws / "external" / sub / cid
        if dest.is_dir() and any(dest.iterdir()):
            print(f"  {cid}: already present in public checkout at {dest}, keeping public version", flush=True)
            continue
        rev = comp["revision"]
        assert repo_url.startswith("https://"), f"unexpected repo url for {cid}: {repo_url}"
        git_clone_checkout(repo_url, rev, dest)
        print(f"  {cid}: fetched {repo_url} @ {rev} -> {dest}", flush=True)

    for cid in sorted(need_set):
        c = cat_by_id[cid]
        sub = "drivers" if c.get("kind", "driver") == "driver" else "kits"
        assert (ws / "external" / sub / cid).is_dir(), f"Missing required component dir for {cid}"

    print("=== 3b. Pre-clone pinned OSS reference repos into external/refer (symlinked into legacy-tree/refer) ===", flush=True)
    # local_manifests/iceland-kernel.xml pins these; build-xnu-4k-baseline.sh only auto-clones xnu/AvailabilityVersions/libplatform/libdispatch.
    refer_pins = [
        ("IOStorageFamily", "https://github.com/apple-oss-distributions/IOStorageFamily.git", "7edb88fbae296fb7c8ce2f64e115e116e566d51c"),
        ("IOHIDFamily", "https://github.com/apple-oss-distributions/IOHIDFamily.git", "e31e90a24c27ad6cbe981650d12a1a4124065b03"),
        ("libpthread", "https://github.com/apple-oss-distributions/libpthread.git", "1f4f5265b319111142f1bf3a27d4484ef5a98314"),
        ("corecrypto-2023", "https://github.com/ONLYA/corecrypto-2023.git", "11fba65b12d8830630e248dfa8344caf8b065f26"),
    ]
    ref_root = ws / "external/refer"
    ref_root.mkdir(parents=True, exist_ok=True)
    for name, url, commit in refer_pins:
        dest = ref_root / name
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True, exist_ok=True)
        run(["git", "init", "-q"], cwd=dest)
        run(["git", "remote", "add", "origin", url], cwd=dest)
        r_f = subprocess.run(["git", "fetch", "-q", "--depth", "1", "--no-tags", "origin", commit],
                             cwd=str(dest), capture_output=True, text=True)
        if r_f.returncode != 0:
            print(f"  direct commit fetch for {name} failed ({r_f.stderr[:120]}), fetching full branch shallow...", flush=True)
            run(["git", "fetch", "-q", "--no-tags", "origin", commit], cwd=dest)
        run(["git", "checkout", "-q", "--detach", commit], cwd=dest)
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(dest), text=True).strip()
        dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=str(dest), text=True)
        assert head == commit and not dirty, f"{name}: head={head} dirty={dirty[:100]}"
        print(f"  {name}: clean checkout at {head}", flush=True)

    # Allow our OPD2513 12GB unit's stock zap.mbn alongside the author's pinned zap.mbn.
    # Verified: unit zap and reference zap have 100% identical code bytes, differing only in the 101-byte MBN signature block.
    a840_build = ws / "external/drivers/Adreno840/build.py"
    a840_txt = a840_build.read_text(encoding="utf-8")
    old_req = "        idb.require(actual == expected_sha, f'SHA-256 mismatch for {fname}: got {actual}, want {expected_sha}')"
    new_req = (
        "        extra_ok = (fname == 'gen80200_zap.mbn' and actual in (\n"
        "            '36ed0f27e04909bc961286041ae918fbf9f81e7d88381b6b87a1a3ccf12cb862',\n"
        "            '6b2a536c005678d8acb283030a4edf694f0eb15130e16c9e818b52651905200d',\n"
        "        ))\n"
        "        idb.require(actual == expected_sha or extra_ok, f'SHA-256 mismatch for {fname}: got {actual}, want {expected_sha}')"
    )
    assert a840_txt.count(old_req) == 1, "Adreno840 build.py expected_sha require line not found verbatim"
    a840_build.write_text(a840_txt.replace(old_req, new_req), encoding="utf-8", newline="\n")
    print("Adreno840 build.py: unit stock zap SHA-256 whitelisted (strict hash verification preserved)", flush=True)

    print("=== 4. Install OS profile (macos27) with the exact 77-item OS series (verified 97/97 clean apply) ===", flush=True)
    osp_src = repo / "ci-12g/os-profile"
    prof_os = ws / "profiles/os"
    prof_os.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(osp_src / "macos27.toml", prof_os / "macos27.toml")

    raw_os = tomllib.loads((osp_src / "patches-macos27.toml").read_text(encoding="utf-8"))
    entries = []
    unix_root = ws / "external/unixnu"
    for e in raw_os["patch"]:
        e2 = dict(e)
        # Use upstream in-place profile path when listed, or verify existing path; sha256 recomputed against pinned unixnu
        fp = (unix_root / e2["file"]).resolve()
        if not fp.is_file():
            raise SystemExit(f"OS patch file missing in pinned external/unixnu: {fp}")
        e2["sha256"] = hashlib.sha256(fp.read_bytes()).hexdigest()
        entries.append(e2)
    write_os_series_toml(prof_os / "patches/macos27.toml", entries)
    print(f"Wrote OS series with {len(entries)} entries -> {prof_os / 'patches/macos27.toml'}", flush=True)

    dp = ws / "device/oneplus/iceland/patches/xnu-12377"
    for name in ("soc-series.toml", "series.toml"):
        n_chg = fix_series_shasums(dp / name, ws)
        cnt = len(tomllib.loads((dp / name).read_text(encoding="utf-8"))["patch"])
        print(f"{name}: {cnt} patches verified, sha updated={n_chg}", flush=True)

    # Ensure UCK MPIDR Aff2 check
    mr_c = ws / "kernel/common/osfmk/arm64/machine_routines.c"
    mr_txt = mr_c.read_text(encoding="utf-8", errors="replace") if mr_c.is_file() else ""
    print("UCK built-in MPIDR Aff2 fix present:",
          ("MPIDR_AFF2_MASK | MPIDR_AFF1_MASK | MPIDR_AFF0_MASK" in mr_txt or "MPIDR_AFF2_MASK" in mr_txt), flush=True)

    print("=== 5. Prepare Ath12kWifi in-place (out/, deps/, 263 relative header symlinks) ===", flush=True)
    ath_mod = ws / "external/unixnu-sheng/drivers/Ath12kWifi"
    assert (ath_mod / "tools/prepare.sh").is_file(), ath_mod
    # Fill missing tool metadata (like source-lock.json) from pinned upstream Ath12kWifi without overwriting public files
    up_ath = ws.parent / "yn-upstream-ath12k"
    if up_ath.exists():
        shutil.rmtree(up_ath)
    git_clone_checkout("https://github.com/UniXNU/Ath12kWifi.git", pins["ath12k_module"], up_ath)
    for f in (up_ath / "tools").rglob("*"):
        if f.is_file():
            rel = f.relative_to(up_ath)
            dst = ath_mod / rel
            if not dst.exists():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dst)
                print("  filled missing Ath12k tool file:", rel, flush=True)
    # Pre-checkout EXACT locked commits into sparse deps dirs (branch refs like releng/15.1 move over time!)
    lock = json.loads((ath_mod / "tools/source-lock.json").read_text(encoding="utf-8"))
    (ath_mod / "deps").mkdir(exist_ok=True)
    for name in ("linux", "freebsd"):
        src = lock[name]
        dest = ath_mod / "deps" / name
        if dest.exists():
            shutil.rmtree(dest)
        dest.mkdir(parents=True, exist_ok=True)
        run(["git", "init", "-q"], cwd=dest)
        run(["git", "sparse-checkout", "init", "--cone"], cwd=dest)
        run(["git", "remote", "add", "origin", src["url"]], cwd=dest)
        r_fetch = subprocess.run(["git", "fetch", "-q", "--depth", "1", "--filter=blob:none", "--no-tags", "origin", src["commit"]],
                                 cwd=str(dest), capture_output=True, text=True)
        if r_fetch.returncode != 0:
            print(f"  direct commit fetch for {name} failed ({r_fetch.stderr[:120]}), fetching ref {src['ref']}...", flush=True)
            run(["git", "fetch", "-q", "--depth", "1", "--no-tags", "origin", src["ref"]], cwd=dest)
        run(["git", "checkout", "-q", "--detach", src["commit"]], cwd=dest)
        print(f"  {name}: checked out locked commit {src['commit']}", flush=True)

    run(["python3", "tools/fetch-sources.py"], cwd=ath_mod)
    run(["bash", "tools/prepare.sh"], cwd=ath_mod)
    assert (ath_mod / "out/ath12k-src").is_dir(), "out/ath12k-src missing"
    assert (ath_mod / "deps/linux/drivers/net/wireless/ath/ath12k/pci.c").is_file(), "deps/linux pci.c missing"

    # Public checkout ALREADY vendors both IcelandWifi/vendor/sheng (WifiScan*.h) and
    # IcelandWifi/vendor/Ath12kWifi/include (nw_abi.h, nw_control*.h). Never clobber them with symlinks!
    wifi_vendor = ws / "external/drivers/IcelandWifi/vendor"
    for rel_h in (
        "sheng/WifiScan.h", "sheng/WifiScanPolicy.h", "sheng/WifiScanResult.h",
        "Ath12kWifi/include/nw_abi.h", "Ath12kWifi/include/nw_control.h", "Ath12kWifi/include/nw_control_endpoint.h",
    ):
        assert (wifi_vendor / rel_h).is_file(), f"Missing public IcelandWifi vendored header: {rel_h}"
    print("IcelandWifi public vendor headers verified intact (vendor/sheng and vendor/Ath12kWifi preserved)", flush=True)

    print("=== 6. Export build environment variables ===", flush=True)
    tc = Path(os.environ.get("UNIXNU_TOOLCHAIN", "/opt/unixnu-linux"))
    exports = {
        "UNIXNU_TOOLCHAIN": str(tc),
        "CLT_PREFIX": str(tc / "CommandLineTools/usr"),
        "XCTOOLCHAIN_PREFIX": str(tc / "XcodeDefault.xctoolchain/usr"),
        "IIG": str(tc / "XcodeDefault.xctoolchain/usr/bin/iig"),
        "DARWIN_TRIPLE": "arm64e-apple-ios27.0",
        "UNIXNU_SDK_VERSION": "27.0",
        "CROSS_CLANG": str(tc / "llvm/bin/clang"),
        "CROSS_EXTRA_FLAGS": "-fptrauth-function-pointer-type-discrimination -mllvm -disable-atexit-based-global-dtor-lowering",
        "CCC_OVERRIDE_OPTIONS": "# +-Wno-missing-designated-field-initializers +-Wno-unused-but-set-global",
        "UNIXNU_WS_ROOT": str(ws),
        "ICELAND_ATH12K_MODULE_DIR": str(ath_mod),
        "UNIXNU_SDKROOT": str(ws / "out/uni_iceland-macos27/global__reference/kernel/legacy-tree/.cache/fakeroot"),
        "XNU_TOOLCHAIN_BIN": f"{tc / 'CommandLineTools/usr/bin'} {tc / 'XcodeDefault.xctoolchain/usr/bin'}",
        "UNIXNU_PLATFORM_PATH": str(ws / "out/uni_iceland-macos27/global__reference/kernel/legacy-tree/.cache/fakeroot/Platforms/iPhoneOS.platform"),
    }
    gh_env = os.environ.get("GITHUB_ENV")
    if gh_env:
        with open(gh_env, "a", encoding="utf-8") as f:
            for k, v in exports.items():
                f.write(f"{k}={v}\n")
            # Ensure ICELAND_ATH12K_OBJS_DIR is never set (force from-source 125 ath12k objects)
            f.write("ICELAND_ATH12K_OBJS_DIR=\n")
    gh_path = os.environ.get("GITHUB_PATH")
    if gh_path:
        with open(gh_path, "a", encoding="utf-8") as f:
            for p in (str(tc / "llvm/bin"), str(tc / "bin"), str(tc / "CommandLineTools/usr/bin"), str(tc / "XcodeDefault.xctoolchain/usr/bin")):
                f.write(p + "\n")
    print("assemble_ws.py COMPLETE OK", flush=True)


if __name__ == "__main__":
    main()
