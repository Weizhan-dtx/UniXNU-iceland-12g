#!/usr/bin/env python3
import gzip, hashlib, re, struct, zlib
from pathlib import Path

def _req(cond, msg=''):
    if not cond:
        raise RuntimeError(str(msg) if msg else 'require failed')

TOFF = 0x3000D0
MAGIC_U64 = 0x4F50443235313350


def parse_and_read_fat(fat):
    bps = struct.unpack_from("<H", fat, 11)[0]
    spc = fat[13]
    rsvd = struct.unpack_from("<H", fat, 14)[0]
    nfats = fat[16]
    fatsz = struct.unpack_from("<I", fat, 36)[0]
    root_clus = struct.unpack_from("<I", fat, 44)[0]
    fat_off = rsvd * bps
    data_off = (rsvd + nfats * fatsz) * bps
    csz = bps * spc

    def chain(c):
        out, seen = [], set()
        while 2 <= c < 0x0FFFFFF8 and c not in seen:
            seen.add(c)
            out.append(c)
            c = struct.unpack_from("<I", fat, fat_off + c * 4)[0] & 0x0FFFFFFF
        return out

    files = {}
    dirs = set()

    def walk(clus, prefix):
        raw = b"".join(fat[data_off + (c - 2) * csz: data_off + (c - 1) * csz] for c in chain(clus))
        lfn = {}
        for i in range(0, len(raw), 32):
            e = raw[i:i + 32]
            if e[0] == 0:
                break
            if e[0] == 0xE5:
                continue
            attr = e[11]
            if attr == 0x0F:
                seq = e[0] & 0x1F
                part = (e[1:11] + e[14:26] + e[28:32]).decode("utf-16le", errors="ignore").split("\uffff")[0].split("\x00")[0]
                lfn[seq] = part
                continue
            if lfn:
                name = "".join(lfn[k] for k in sorted(lfn))
            else:
                base = e[:8].decode().rstrip()
                ext = e[8:11].decode().rstrip()
                name = base + ("." + ext if ext else "")
            lfn = {}
            cl = (struct.unpack_from("<H", e, 20)[0] << 16) | struct.unpack_from("<H", e, 26)[0]
            sz = struct.unpack_from("<I", e, 28)[0]
            full = prefix + "/" + name
            if attr & 0x10:
                if name not in (".", "..") and cl >= 2:
                    dirs.add(full)
                    walk(cl, full)
            else:
                ch = chain(cl) if cl >= 2 else []
                files[full] = b"".join(fat[data_off + (cc - 2) * csz: data_off + (cc - 1) * csz] for cc in ch)[:sz]

    walk(root_clus, "")
    return files, dirs


def build_fat200(files, dirs):
    old_img = Path(r"D:/下载/workbuddy/2026-12-30-09-56-39/cloud-images-wsstack1/boot-opd2513-embedded.img").read_bytes()
    do = zlib.decompressobj(16 + zlib.MAX_WBITS)
    dec_old = do.decompress(old_img[4096:4096 + struct.unpack_from("<I", old_img, 8)[0]]) + do.flush()
    fat_old200 = dec_old[TOFF + 16:TOFF + 16 + struct.unpack_from("<Q", dec_old, TOFF + 8)[0]]

    bps = struct.unpack_from("<H", fat_old200, 11)[0]
    spc = fat_old200[13]
    rsvd = struct.unpack_from("<H", fat_old200, 14)[0]
    nfats = fat_old200[16]
    fatsz = struct.unpack_from("<I", fat_old200, 36)[0]
    totsec = struct.unpack_from("<I", fat_old200, 32)[0]
    data_off = (rsvd + nfats * fatsz) * bps
    csz = bps * spc
    vol = bytearray(totsec * bps)
    vol[:data_off] = fat_old200[:data_off]
    n_clusters = (totsec - (rsvd + nfats * fatsz)) // spc
    assert n_clusters >= 65525
    for t in range(nfats):
        base = (rsvd + t * fatsz) * bps
        for c in range(2, (fatsz * bps) // 4):
            struct.pack_into("<I", vol, base + c * 4, 0)

    fat_ent = [0] * (n_clusters + 2)
    fat_ent[0] = struct.unpack_from("<I", fat_old200, rsvd * bps)[0]
    fat_ent[1] = struct.unpack_from("<I", fat_old200, rsvd * bps + 4)[0]
    next_free = 2

    def alloc_chain(count):
        nonlocal next_free
        cls = []
        while len(cls) < count:
            assert next_free < n_clusters + 2
            cls.append(next_free)
            next_free += 1
        for i, c in enumerate(cls):
            fat_ent[c] = cls[i + 1] if i + 1 < len(cls) else 0x0FFFFFFF
        return cls

    def clus_write(clus_list, data_bytes):
        for idx, c in enumerate(clus_list):
            off = data_off + (c - 2) * csz
            chunk = data_bytes[idx * csz:(idx + 1) * csz]
            vol[off:off + len(chunk)] = chunk

    def lfn_checksum(s):
        v = 0
        for b in s:
            v = (((v & 1) << 7) | (v >> 1)) + b
            v &= 0xFF
        return v

    def short11_for(name, used):
        base, ext = (name.rsplit(".", 1) + [""])[:2] if "." in name else (name, "")
        cb = re.sub(r"[^A-Za-z0-9_$~]", "_", base).upper()[:8]
        ce = re.sub(r"[^A-Za-z0-9_$~]", "_", ext).upper()[:3]
        if cb and cb == base.upper() and ce == ext.upper() and "~" not in cb:
            k = (cb.ljust(8) + ce.ljust(3))
            if k not in used:
                used.add(k)
                return k.encode("ascii"), True
        stem = re.sub(r"[^A-Z0-9]", "", cb)[:6] or "F"
        n = 1
        while True:
            s8 = f"{stem}~{n}"[:8].ljust(8)
            k = s8 + ce.ljust(3)
            if k not in used:
                used.add(k)
                return k.encode("ascii"), False
            n += 1

    def entries_for(name, attr, clus, size, used):
        s11, simple = short11_for(name, used)
        need_lfn = (not simple) or (name != name.upper())
        out = []
        if need_lfn:
            units = [ord(c) for c in name] + [0]
            while len(units) % 13:
                units.append(0xFFFF)
            chk = lfn_checksum(s11)
            nch = len(units) // 13
            offs = [1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30]
            for seq in range(nch, 0, -1):
                e = bytearray(32)
                e[0] = seq | (0x40 if seq == nch else 0)
                e[11] = 0x0F
                e[13] = chk
                for o, u in zip(offs, units[(seq - 1) * 13:seq * 13]):
                    struct.pack_into("<H", e, o, u)
                out.append(bytes(e))
        e = bytearray(32)
        e[0:11] = s11
        e[11] = attr
        struct.pack_into("<HH", e, 16, 0x21, 0x21)
        struct.pack_into("<H", e, 20, (clus >> 16) & 0xFFFF)
        struct.pack_into("<H", e, 24, 0x21)
        struct.pack_into("<H", e, 26, clus & 0xFFFF)
        struct.pack_into("<I", e, 28, size)
        out.append(bytes(e))
        return out

    all_dirs = {""}
    for p in dirs:
        parts = p.strip("/").split("/")
        for i in range(1, len(parts) + 1):
            all_dirs.add("/" + "/".join(parts[:i]))
    child_map = {d: [] for d in all_dirs}
    for d in all_dirs:
        if d != "":
            parent = d[:d.rfind("/")]
            child_map[parent].append(("dir", d.rsplit("/", 1)[1], d))
    for full in files:
        parent, name = full.rsplit("/", 1)
        child_map[parent].append(("file", name, full))

    ordered = sorted(all_dirs, key=lambda p: (0 if p == "" else p.count("/")))
    dir_clus = {}
    used_map = {}
    for d in ordered:
        wb = sum((len(nm) // 13 + 2) * 32 for _, nm, _ in child_map[d]) + (64 if d != "" else 0)
        dir_clus[d] = alloc_chain(max(1, (wb + csz - 1) // csz))
        used_map[d] = set()

    def dot_entry(label, target):
        e = bytearray(32)
        e[0:11] = label.ljust(11, " ").encode("ascii")
        e[11] = 0x10
        struct.pack_into("<H", e, 20, (target >> 16) & 0xFFFF)
        struct.pack_into("<H", e, 24, 0x21)
        struct.pack_into("<H", e, 26, target & 0xFFFF)
        struct.pack_into("<I", e, 28, 0)
        return bytes(e)

    for d in ordered:
        used_s = used_map[d]
        ents = []
        if d != "":
            parent = d[:d.rfind("/")]
            pf = dir_clus[parent][0] if parent != "" else 0
            ents.append(dot_entry(".", dir_clus[d][0]))
            ents.append(dot_entry("..", pf))
        for kind, nm, full in sorted(child_map[d], key=lambda x: x[1]):
            if kind == "dir":
                ents += entries_for(nm, 0x10, dir_clus[full][0], 0, used_s)
        for kind, nm, full in sorted(child_map[d], key=lambda x: x[1]):
            if kind == "file":
                content = files[full]
                nfc = (len(content) + csz - 1) // csz
                fcl = alloc_chain(nfc)
                clus_write(fcl, content)
                ents += entries_for(nm, 0x20, fcl[0] if fcl else 0, len(content), used_s)
        raw = b"".join(ents)
        assert len(raw) <= len(dir_clus[d]) * csz
        clus_write(dir_clus[d], raw + b"\x00" * (len(dir_clus[d]) * csz - len(raw)))

    for t in range(nfats):
        base = (rsvd + t * fatsz) * bps
        for c in range(n_clusters + 2):
            struct.pack_into("<I", vol, base + c * 4, fat_ent[c])
    fo = struct.unpack_from("<I", vol, 48)[0] * bps
    free_cnt = sum(1 for c in range(2, n_clusters + 2) if fat_ent[c] == 0)
    struct.pack_into("<II", vol, fo + 488, free_cnt, next_free)
    return bytes(vol)




# ---- NGPUADD2 ----
def pad8(b):
    return b + b"\x00" * ((-len(b)) % 8)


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