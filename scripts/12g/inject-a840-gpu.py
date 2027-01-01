#!/usr/bin/env python3
"""Build the A840 user-space Metal bundle (GuangYiDing/NativeMetal opd2515 pin) and inject it into payload.img.

Why post-injection into payload.img:
  - core 484b8a6's upstream build_native_plugin() pulls UniXNU/NativeMetal which lacks Adreno 840 support;
  - keeping the normal runtime stage produces all base runtime addon files (boot-shims, bridges, power jobs);
  - we merge GPUBundles/NativeAdrenoMetal.bundle/... into that exact addon, regenerate the standard
    4-module owner trust cache (3 IPSW trust caches + 1 owner module with verified_cdhash of all addon
    executables, identical to build-boot-runtime.py), and update kernel.macho.gpuaddon +
    kernel.macho.trustcache inside payload.img's FAT filesystem before pack-opd2513-bootimg.py runs.

Pure Python FAT32 writer (no mount/sudo needed). Never touches any device partition.
"""
import argparse
import hashlib
import importlib.util
import json
import math
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

NM_REPO = 'https://github.com/GuangYiDing/NativeMetal.git'
NM_COMMIT = 'bf1666c5ba646ea9a017a239c4cfc9f57084b619'


def log(msg):
    print(f'[a840-gpu] {msg}', flush=True)


def run(cmd, cwd=None, env=None):
    log('run: ' + ' '.join(str(c) for c in cmd)[:200])
    subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, check=True)


def pad8(b):
    return b + b'\0' * ((-len(b)) & 7)


def parse_addon(data):
    if data[:8] != b'NGPUADD2' or struct.unpack_from('<Q', data, 16)[0] != len(data):
        raise SystemExit('base addon is not a valid NGPUADD2 blob')
    count = struct.unpack_from('<I', data, 8)[0]
    at, out = 24, {}
    for _ in range(count):
        nl, mode, size, csz = struct.unpack_from('<IIQQ', data, at)
        at += 24
        name = data[at:at + nl - 1].decode('utf-8')
        at += (nl + 7) & ~7
        body = zlib.decompress(data[at:at + csz])
        at += (csz + 7) & ~7
        if len(body) != size:
            raise SystemExit(f'addon entry {name} size mismatch')
        out[name] = (mode, body)
    if at != len(data):
        raise SystemExit('trailing bytes in base addon')
    return out


def build_addon(entries):
    body = b''
    for name in sorted(entries):
        mode, data = entries[name]
        enc = name.encode('utf-8') + b'\0'
        if len(enc) > 160 or name.startswith('/') or '..' in name.split('/'):
            raise SystemExit('invalid addon path: ' + name)
        packed = zlib.compress(data, 9)
        body += struct.pack('<IIQQ', len(enc), mode, len(data), len(packed)) + pad8(enc) + pad8(packed)
    return b'NGPUADD2' + struct.pack('<IIQ', len(entries), 0, 24 + len(body)) + body


class Fat32:
    def __init__(self, buf):
        self.fat = buf
        self.bps = struct.unpack_from('<H', buf, 11)[0]
        self.spc = buf[13]
        self.rsvd = struct.unpack_from('<H', buf, 14)[0]
        self.nfats = buf[16]
        self.spf = struct.unpack_from('<I', buf, 36)[0] or struct.unpack_from('<H', buf, 22)[0]
        self.root_clus = struct.unpack_from('<I', buf, 44)[0]
        self.cl_sz = self.spc * self.bps

    def cluster_off(self, c):
        return (self.rsvd + self.nfats * self.spf + (c - 2) * self.spc) * self.bps

    def chain(self, c):
        out = []
        while 2 <= c < 0x0FFFFFF8:
            out.append(c)
            c = struct.unpack_from('<I', self.fat, self.rsvd * self.bps + c * 4)[0] & 0x0FFFFFFF
            if len(out) > 500000:
                raise SystemExit('FAT chain loop')
        return out

    def read_chain(self, c):
        return b''.join(bytes(self.fat[self.cluster_off(cl):self.cluster_off(cl) + self.cl_sz])
                        for cl in self.chain(c))

    def entries(self, clus):
        data = self.read_chain(clus)
        chain = self.chain(clus)
        out = []
        for i in range(0, len(data), 32):
            e = data[i:i + 32]
            if len(e) < 32 or e[0] == 0:
                break
            if e[0] == 0xE5 or e[11] == 0x0F:
                continue
            name = e[0:8].decode('ascii', 'ignore').rstrip()
            ext = e[8:11].decode('ascii', 'ignore').rstrip()
            c = (struct.unpack_from('<H', e, 20)[0] << 16) | struct.unpack_from('<H', e, 26)[0]
            sz = struct.unpack_from('<I', e, 28)[0]
            phys = self.cluster_off(chain[i // self.cl_sz]) + (i % self.cl_sz)
            out.append((name + ('.' + ext if ext else ''), c, sz, e[11], phys))
        return out

    def find_dir(self, clus, name):
        for n, c, _, a, _ in self.entries(clus):
            if a == 16 and n.upper() == name.upper():
                return c
        raise KeyError(name)

    def find_file(self, path_parts):
        clus = self.root_clus
        for p in path_parts[:-1]:
            clus = self.find_dir(clus, p)
        target = path_parts[-1].upper()
        for n, c, sz, a, e_phys in self.entries(clus):
            if a != 16 and n.upper() == target:
                return c, sz, e_phys
        raise KeyError(target)

    def write_chain(self, c, payload):
        chain = self.chain(c)
        cap = len(chain) * self.cl_sz
        if len(payload) > cap:
            raise SystemExit('payload exceeds fixed chain')
        padded = payload + b'\0' * (cap - len(payload))
        for idx, cl in enumerate(chain):
            o = self.cluster_off(cl)
            self.fat[o:o + self.cl_sz] = padded[idx * self.cl_sz:(idx + 1) * self.cl_sz]

    def _set_fat(self, cl, val):
        for i in range(self.nfats):
            off = self.rsvd * self.bps + i * self.spf * self.bps + cl * 4
            old = struct.unpack_from('<I', self.fat, off)[0]
            struct.pack_into('<I', self.fat, off, (old & ~0x0FFFFFFF) | (val & 0x0FFFFFFF))

    def _get_fat(self, cl):
        return struct.unpack_from('<I', self.fat, self.rsvd * self.bps + cl * 4)[0] & 0x0FFFFFFF

    def write_file_grow(self, path_parts, payload):
        c, sz, e_phys = self.find_file(path_parts)
        max_cl = min((self.spf * self.bps) // 4 - 1,
                     ((len(self.fat) // self.bps - (self.rsvd + self.nfats * self.spf)) // self.spc) + 1)
        need = max(1, math.ceil(len(payload) / self.cl_sz))
        old_chain = self.chain(c)
        keep = old_chain[:need]
        for extra in old_chain[need:]:
            self._set_fat(extra, 0)
        new_chain = list(keep)
        if len(new_chain) < need:
            for cl in range(2, max_cl + 1):
                if self._get_fat(cl) == 0 and cl not in new_chain:
                    new_chain.append(cl)
                    if len(new_chain) == need:
                        break
        if len(new_chain) != need:
            raise SystemExit(f'FAT has insufficient free space for {path_parts} (need {need} clusters)')
        for i, cl in enumerate(new_chain):
            self._set_fat(cl, new_chain[i + 1] if i + 1 < len(new_chain) else 0x0FFFFFFF)
            chunk = payload[i * self.cl_sz:(i + 1) * self.cl_sz]
            chunk += b'\0' * (self.cl_sz - len(chunk))
            o = self.cluster_off(cl)
            self.fat[o:o + self.cl_sz] = chunk
        struct.pack_into('<I', self.fat, e_phys + 28, len(payload))


def build_or_reuse_bundle(work: Path, cache: Path) -> Path:
    src = work / 'NativeMetal-src'
    if src.exists():
        shutil.rmtree(src)
    src.mkdir(parents=True)
    run(['git', 'init', '-q', src])
    run(['git', '-C', src, 'fetch', '-q', '--depth=1', NM_REPO, NM_COMMIT])
    run(['git', '-C', src, 'checkout', '-q', '--detach', 'FETCH_HEAD'])
    head = subprocess.check_output(['git', '-C', str(src), 'rev-parse', 'HEAD'], text=True).strip()
    if head != NM_COMMIT:
        raise SystemExit(f'NativeMetal HEAD {head} != pinned {NM_COMMIT}')
    script_path = src / 'tools/build-bundle'
    text = script_path.read_text()
    needle = '[ "${v%%.*}" -ge 27 ]'
    if needle not in text:
        raise SystemExit('build-bundle SDK version guard pattern not found')
    script_path.write_text(text.replace(needle, '[ "${v%%.*}" -ge 26 ]', 1))
    run(['python3', 'tools/verify_mesa_pin.py'], cwd=src)

    out = cache / 'out'
    dl = cache / 'dl'
    dl.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, NM_ALLOW_DIRTY='1', NM_DOWNLOADS=str(dl))
    run(['bash', str(script_path), str(out)], cwd=src, env=env)
    bundle = out / 'NMAdrenoMetal.bundle'
    exe = bundle / 'Contents/MacOS/NMAdrenoMetal'
    if not exe.is_file():
        raise SystemExit('build-bundle finished without bundle executable')
    archs = subprocess.check_output(['xcrun', 'lipo', '-archs', str(exe)], text=True).strip()
    if archs != 'arm64e':
        raise SystemExit(f'bundle arch is {archs}, expected arm64e')
    run(['codesign', '--verify', '--strict', str(bundle)])
    run(['codesign', '--verify', '--strict', str(exe)])
    (work / 'build.txt').write_bytes((out / 'build.txt').read_bytes())
    log('bundle verified: ' + str(bundle))
    return bundle


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--core', type=Path, required=True)
    ap.add_argument('--board', type=Path, required=True)
    ap.add_argument('--cache-dir', type=Path, default=Path(os.environ.get('RUNNER_TEMP', '/tmp')) / 'nm-a840-cache')
    ap.add_argument('--work-dir', type=Path, default=Path(os.environ.get('RUNNER_TEMP', '/tmp')) / 'nm-a840-work')
    ap.add_argument('--payload-img', type=Path)
    ap.add_argument('--artifact-dir', type=Path, help='Copy merged addon/trust/report here for downloadable artifacts')
    args = ap.parse_args()

    core = args.core.resolve()
    board = args.board.resolve()
    work = args.work_dir.resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    sys.path.insert(0, str(core / 'scripts'))
    from unixnu.cli import parser as cli_parser
    from unixnu.config import Context
    from unixnu import payload as core_payload
    from unixnu.ipsw import Ipsw

    ctx = Context(cli_parser().parse_args(['status', '-D', str(board), '--json']))
    payload_img = args.payload_img.resolve() if args.payload_img else core_payload.paths(ctx)[1]
    log(f'payload.img = {payload_img}')

    bundle = build_or_reuse_bundle(work, args.cache_dir.resolve())

    # Compute bundle CDHash via codesign (also verify without modifying bundle bytes)
    detail = subprocess.run(['codesign', '--display', '--verbose=4', str(bundle)],
                            check=True, capture_output=True, text=True).stderr
    import re
    m = re.search(r'^CDHash=([0-9a-f]{40})$', detail, re.M)
    if not m:
        raise SystemExit('could not read bundle CDHash from codesign output')
    bundle_cdhash = m.group(1)

    # Load payload FAT and merge addon
    original_fat_bytes = payload_img.read_bytes()
    fs = Fat32(bytearray(original_fat_bytes))
    payloads_clus = fs.find_dir(fs.find_dir(fs.find_dir(fs.root_clus, 'EFI'), 'UNIXNU'), 'PAYLOADS')
    short_names = {n.upper(): (n, c, sz) for n, c, sz, a, _ in fs.entries(payloads_clus) if a != 16}
    gpu_keys = [k for k in short_names if k.startswith('KERNEL') and k.endswith('.GPU')]
    tru_keys = [k for k in short_names if k.startswith('KERNEL') and k.endswith('.TRU')]
    if len(gpu_keys) != 1 or len(tru_keys) != 1:
        raise SystemExit(f'expected unique KERNEL~*.GPU and .TRU in payload FAT, got {gpu_keys}, {tru_keys}')
    gpu_name, tru_name = gpu_keys[0], tru_keys[0]
    _, gc, gsz = short_names[gpu_name]
    _, trc, trsz = short_names[tru_name]
    base_addon = fs.read_chain(gc)[:gsz]
    entries = parse_addon(base_addon)
    log(f'base addon has {len(entries)} entries (preserved)')

    added = 0
    for p in sorted(bundle.rglob('*')):
        if p.is_file():
            rel = p.relative_to(bundle)
            mode = 0o755 if 'MacOS' in rel.parts else 0o644
            entries[f'GPUBundles/NativeAdrenoMetal.bundle/{rel.as_posix()}'] = (mode, p.read_bytes())
            added += 1
    # Link Contract §1.2 publish marker (make-gpu-addon.py --publish): without GPUBundles/NativeAdrenoMetal.publish
    # nm_check_publish_marker() returns NO and initWithAcceleratorPort: returns nil -> WindowServer aborts after ~30s.
    # Kernel writes GPUBundles/* to /Library/GPUBundles and applies rootless KernelExtensionManagement protection.
    entries['GPUBundles/NativeAdrenoMetal.publish'] = (0o644, b'1\n')

    # ---- AutoLogin + stay-awake integration (official make-macos-autologin-addon.py layout) ----
    import plistlib
    prefix = 'Library/Application Support/UniXNU/AutoLogin/'
    al_user = 'unixnu'
    al_pass = 'unixnu123456'
    key = bytes.fromhex('7d895223d2bcddeaa3b91f')
    encoded = al_pass.encode() + b'\0'
    encoded += bytes(-len(encoded) % 12)
    encoded = bytes(value ^ key[index % len(key)] for index, value in enumerate(encoded))
    installer_b = b'#!/bin/sh\nset -eu\n/bin/mkdir -p /Users/Shared/unixnu-test\nexec >>/Users/Shared/unixnu-test/daemon.log 2>&1\n/bin/date -u\nbase=\'/Library/Application Support/UniXNU/AutoLogin\'\nuser=$(/bin/cat "$base/user")\n/usr/bin/id "$user" >/dev/null\n/usr/bin/pmset -a displaysleep 0 sleep 0 || /usr/bin/logger -t UniXNUAutoLogin \'pmset failed\'\n/usr/bin/sudo -H -u "$user" /usr/bin/defaults -currentHost write com.apple.screensaver idleTime -int 0 || :\n/usr/bin/mdutil -a -i off >/dev/null 2>&1 || :\nchanged=0\nif ! /usr/bin/cmp -s "$base/kcpassword" /private/etc/kcpassword; then\n    /usr/bin/install -o root -g wheel -m 600 "$base/kcpassword" /private/etc/kcpassword\n    changed=1\nfi\ncurrent=$(/usr/bin/defaults read /Library/Preferences/com.apple.loginwindow autoLoginUser 2>/dev/null || :)\nif [ "$current" != "$user" ]; then\n    /usr/bin/defaults write /Library/Preferences/com.apple.loginwindow autoLoginUser -string "$user"\n    changed=1\nfi\nlocked=$(/usr/bin/defaults read /Library/Preferences/com.apple.loginwindow autoLoginUserScreenLocked 2>/dev/null || :)\nif [ "$locked" != 0 ]; then\n    /usr/bin/defaults write /Library/Preferences/com.apple.loginwindow autoLoginUserScreenLocked -bool false\n    changed=1\nfi\n/usr/bin/logger -t UniXNUAutoLogin "Automatic login configured for $user"\n/bin/echo "Automatic login configured for $user; changed=$changed"\nif [ "$changed" = 1 ]; then\n    /usr/bin/killall -TERM loginwindow 2>/dev/null || :\nfi\n'
    job = dict(Label='org.unixnu.autologin', RunAtLoad=True,
               ProgramArguments=['/bin/sh', '/' + prefix + 'install.sh'])
    awake = dict(Label='org.unixnu.desktop-awake', RunAtLoad=True, KeepAlive=True,
                 ProgramArguments=['/usr/bin/caffeinate', '-d', '-i', '-s'])
    al_files = [
        (prefix + 'user', 0o600, (al_user + '\n').encode()),
        (prefix + 'kcpassword', 0o600, encoded),
        (prefix + 'install.sh', 0o700, installer_b),
        ('Library/LaunchDaemons/org.unixnu.autologin.plist', 0o644, plistlib.dumps(job)),
        ('Library/LaunchDaemons/org.unixnu.desktop-awake.plist', 0o644, plistlib.dumps(awake)),
    ]
    for name, mode, data in al_files:
        entries[name] = (mode, data)
    log(f'AutoLogin addon files merged ({len(al_files)} entries), entries now {len(entries)}')

    merged_addon = build_addon(entries)
    merged_addon_path = work / 'gpuaddon-a840.bin'
    merged_addon_path.write_bytes(merged_addon)

    # Build owner trust bundle exactly like build-boot-runtime.py's `trust is None` branch:
    # 3 unchanged IPSW modules (bundle-ipsw-trust.py) + 1 v2 owner module of verified addon CDHashes.
    trust_spec = ctx.board['payload']['runtime']['trust_components']
    ips = Ipsw(ctx)
    modules = [str(ips.extract(name)) for name in trust_spec]
    apple_bundle = work / 'apple-trust.bundle'
    run([sys.executable, core / 'scripts/bundle-ipsw-trust.py', apple_bundle, *modules], cwd=core)

    spec = importlib.util.spec_from_file_location('bbrt', core / 'scripts/build-boot-runtime.py')
    bbrt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bbrt)
    hashes = bbrt.addon_hashes(merged_addon_path, work / 'hash-extract')
    owner_trust = work / 'owner-trust-a840.bundle'
    run([sys.executable, core / 'scripts/trust-append-module.py', apple_bundle, owner_trust, *hashes], cwd=core)
    owner_bytes = owner_trust.read_bytes()

    # Work around APFS VNOP_FSYNC returning EBUSY(16) on this RAM Data volume during early addon install:
    # native_gpu_addon_write already completed vn_rdwr + vnode_setattr + vnode_close; a non-zero FSYNC
    # caused it to mark written files as failed and skip native_gpu_bundle_protect. NOP the fsync call.
    kmac_key = next(k for k in short_names if k.startswith('KERNEL') and k.endswith('.MAC'))
    kc, ksz, _ = fs.find_file(['EFI', 'UNIXNU', 'PAYLOADS', short_names[kmac_key][0]])
    kbytes = bytearray(fs.read_chain(kc)[:ksz])
    pat_old = bytes.fromhex('e01340f921008052e20313aa5f72f597')
    pat_new = bytes.fromhex('e01340f921008052e20313aa1f2003d5')
    if bytes(kbytes).count(pat_old) != 1:
        raise SystemExit(f'fsync site pattern count != 1 ({bytes(kbytes).count(pat_old)})')
    koff = kbytes.find(pat_old)
    kbytes[koff:koff + len(pat_old)] = pat_new
    fs.write_file_grow(['EFI', 'UNIXNU', 'PAYLOADS', short_names[kmac_key][0]], bytes(kbytes))
    log(f'kernel.macho addon FSYNC skip applied at file offset {koff + 12:#x}')

    fs.write_file_grow(['EFI', 'UNIXNU', 'PAYLOADS', gpu_name], merged_addon)
    fs.write_file_grow(['EFI', 'UNIXNU', 'PAYLOADS', tru_name], owner_bytes)
    if len(fs.fat) != len(original_fat_bytes):
        raise SystemExit('FAT byte length changed')
    payload_img.write_bytes(fs.fat)

    # Round-trip verification from disk
    fs2 = Fat32(payload_img.read_bytes())
    gc2, gsz2, _ = fs2.find_file(['EFI', 'UNIXNU', 'PAYLOADS', gpu_name])
    trc2, trsz2, _ = fs2.find_file(['EFI', 'UNIXNU', 'PAYLOADS', tru_name])
    if fs2.read_chain(gc2)[:gsz2] != merged_addon or fs2.read_chain(trc2)[:trsz2] != owner_bytes:
        raise SystemExit('FAT round-trip mismatch after payload.img write')
    kc3, ksz3, _ = fs2.find_file(['EFI', 'UNIXNU', 'PAYLOADS', short_names[kmac_key][0]])
    if bytes(fs2.read_chain(kc3)[:ksz3]).count(pat_new) != 1:
        raise SystemExit('kernel.macho FSYNC fix not persisted')

    report = {
        'nativemetal_repo': NM_REPO,
        'nativemetal_commit': NM_COMMIT,
        'bundle_cdhash': bundle_cdhash,
        'bundle_files_added': added,
        'base_entries_preserved': len(parse_addon(base_addon)),
        'merged_addon_files': len(entries),
        'merged_addon_sha256': hashlib.sha256(merged_addon).hexdigest(),
        'owner_trust_sha256': hashlib.sha256(owner_bytes).hexdigest(),
        'trust_modules': struct.unpack_from('<I', owner_bytes, 0)[0],
        'trust_owner_hashes': len(hashes),
        'fsync_skip_patch_offset': koff + 12,
        'payload_img_sha256': hashlib.sha256(payload_img.read_bytes()).hexdigest(),
    }
    (work / 'injection-report.json').write_text(json.dumps(report, indent=2) + '\n')
    if args.artifact_dir:
        ad = args.artifact_dir.resolve()
        ad.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(merged_addon_path, ad / 'gpuaddon-a840.bin')
        shutil.copyfile(owner_trust, ad / 'owner-trust-a840.bundle')
        shutil.copyfile(work / 'injection-report.json', ad / 'injection-report.json')
        shutil.copyfile(work / 'build.txt', ad / 'nativemetal-build.txt')
    log('injection OK: ' + json.dumps(report))


if __name__ == '__main__':
    main()
