#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Self-contained offline verifier for clean official-c98200f 12G embedded boot image."""
import os
import struct
import sys
import zlib
from pathlib import Path


class Fat32:
    def __init__(self, data):
        self.b = bytearray(data)
        self.bs = struct.unpack_from("<H", self.b, 11)[0]
        self.spc = self.b[13]
        self.rsvd = struct.unpack_from("<H", self.b, 14)[0]
        self.nf = self.b[16]
        self.fatsz = struct.unpack_from("<I", self.b, 36)[0] or struct.unpack_from("<H", self.b, 22)[0]
        self.fat_off = self.rsvd * self.bs
        self.data_off = (self.rsvd + self.nf * self.fatsz) * self.bs
        self.root_clus = struct.unpack_from("<I", self.b, 44)[0]

    def next_cl(self, c):
        v = struct.unpack_from("<I", self.b, self.fat_off + c * 4)[0] & 0x0FFFFFFF
        return v

    def chain(self, first, size):
        out = bytearray()
        c = first
        clbytes = self.bs * self.spc
        for _ in range(200000):
            if c < 2 or c >= 0x0FFFFFF8:
                break
            off = self.data_off + (c - 2) * clbytes
            out.extend(self.b[off:off + clbytes])
            if len(out) >= size:
                break
            c = self.next_cl(c)
        return bytes(out[:size])

    def dir_entries(self, first, size):
        raw = self.chain(first, size) if size else self._chain_full(first)
        for i in range(0, len(raw) - 31, 32):
            e = raw[i:i + 32]
            if e[0] == 0:
                break
            if e[0] == 0xE5 or (e[11] & 0x0F) == 0x0F:
                continue
            yield e

    def _chain_full(self, first):
        out = bytearray()
        c = first
        clbytes = self.bs * self.spc
        for _ in range(200000):
            if c < 2 or c >= 0x0FFFFFF8:
                break
            off = self.data_off + (c - 2) * clbytes
            out.extend(self.b[off:off + clbytes])
            c = self.next_cl(c)
        return bytes(out)

    def find_83(self, dir_first, name83):
        for e in self.dir_entries(dir_first, 0):
            if e[0:11] == name83:
                hi, lo = struct.unpack_from("<HH", e, 20)[0], struct.unpack_from("<H", e, 26)[0]
                first = (hi << 16) | lo
                sz = struct.unpack_from("<I", e, 28)[0]
                return first, sz
        raise KeyError(f"entry {name83} not found")

    def _83key(self, name):
        if "." in name:
            b, e = name.rsplit(".", 1)
            return (b.ljust(8)[:8] + e.ljust(3)[:3]).encode("ascii")
        return name.ljust(11)[:11].encode("ascii")

    def read_file(self, path83):
        dfirst = self.root_clus
        for part in path83[:-1]:
            nm = self._83key(part)
            dfirst, _ = self.find_83(dfirst, nm)
        fnm = self._83key(path83[-1])
        first, sz = self.find_83(dfirst, fnm)
        return self.chain(first, sz)


def unpack_83(fat_bytes):
    b = fat_bytes
    if b[:8] != b"NGPUADD2":
        raise SystemExit("KERNEL~1.GPU is not NGPUADD2")
    count = struct.unpack_from("<I", b, 8)[0]
    at = 24
    names = []
    for _ in range(count):
        nl, mode, size, csz = struct.unpack_from("<IIQQ", b, at)
        at += 24
        nm = b[at:at + nl - 1].decode("utf-8", "replace")
        names.append(nm)
        at += (nl + 7) & ~7
        at += (csz + 7) & ~7
    return names


def main():
    img_path = Path(os.environ["IMG"])
    raw = img_path.read_bytes()
    # Exact unpack_embedded logic: Android v4 header, empty ramdisk, gzip-compressed kernel stream carrying OPD2513P trailer
    kernel_size, ramdisk_size, os_version, header_size = struct.unpack_from("<4I", raw, 8)
    start = 4096 * max(1, -(-header_size // 4096))
    kernel = raw[start:start + kernel_size]
    uz = zlib.decompressobj(16 + zlib.MAX_WBITS)
    plain = uz.decompress(kernel)
    magic = struct.pack("<Q", 0x4F50443235313350)
    idx = plain.find(magic)
    assert idx > 0, "OPD2513P trailer magic not found in decompressed kernel stream"
    fat_sz = struct.unpack_from("<Q", plain, idx + 8)[0]
    fat_bytes = plain[idx + 16:idx + 16 + fat_sz]
    fs = Fat32(fat_bytes)

    toml_b = fs.read_file(["EFI", "UNIXNU", "UNIXNU~1.TOM"])
    toml = toml_b.decode("utf-8")
    assert len(toml_b) <= 1420, f"TOML size {len(toml_b)} too large"
    line = next(l for l in toml.splitlines() if l.startswith("args = "))
    args = line[len('args = "'):-1].split()
    for req in ("dpu-dfps=144", "vsync=144", "vsync-fixed=1", "vsync-lock=1", "acm_fastsim=1", "acm=0",
                "data-persist=0", "opd2513-panic-reboot=1", "timebase-hz=19200000", "cpufreq=2", "iceland-gpu-dcvs=1",
                "smp=1", "armcpu-spi-ipi=1", "armcpu-self-ipi=1", "armcpu-edge=1",
                "iceland-gpu=11", "gpu-metal=1", "dpu-direct=1", "adsp=2", "audio=3"):
        assert req in args, f"missing expected boot-arg {req} in {args}"
    for bad in ("acm=3", "data-reset=1", "data-reset=2", "data-fua=1",
                "amfi_get_out_of_my_way=1", "cs_enforcement_disable=1"):
        assert bad not in args, f"forbidden arg present: {bad}"
    assert any(a.startswith("opd2513-auto-reboot=") for a in args)
    print(f"[OK] TOML size={len(toml_b)} bytes, args ({sum(len(a)+1 for a in args)-1} B): {' '.join(args)}")

    km = fs.read_file(["EFI", "UNIXNU", "PAYLOADS", "KERNEL~1.MAC"])
    assert b"Native keystore state service" in km, "Erhai KeyStoreStandIn 'Native keystore state service' string missing in kernel.macho!"
    print(f"[OK] kernel.macho ({len(km)} B) contains Erhai KeyStoreStandIn service strings")

    gpu = fs.read_file(["EFI", "UNIXNU", "PAYLOADS", "KERNEL~1.GPU"])
    names = unpack_83(gpu)
    print("[INFO] NGPUADD2 entries:", len(names))
    execs = [n for n in names if n.startswith("GPUBundles/NativeAdrenoMetal.bundle/Contents/MacOS/")]
    print("[INFO] NativeAdrenoMetal executables:", execs)
    assert execs, "NativeAdrenoMetal.bundle/Contents/MacOS/* missing in GPU addon"
    assert "bootshim/apfs_boot_util" in names, "official bootshim/apfs_boot_util missing from runtime GPU addon"
    assert "GPUBundles/NativeAdrenoMetal.publish" in names
    assert "Library/LaunchDaemons/org.unixnu.setup.plist" not in names, "runtime setup LaunchDaemon must NOT be injected!"
    assert "cfg/setup.sh" not in names
    print("[OK] A840 NativeMetal bundle + publish marker present; zero org.unixnu.setup runtime scripts in addon")

    _ = fs.read_file(["EFI", "UNIXNU", "PAYLOADS", "SCRATC~1.IMG"])
    print("[OK] Data seed SCRATC~1.IMG present in FAT")
    assert len(raw) < 99_000_000, f"image too large for 96MiB boot budget: {len(raw)}"
    print(f"[OK] ALL OFFLINE CLEAN-IMAGE CHECKS PASSED (img size={len(raw)} B)")


if __name__ == "__main__":
    main()
