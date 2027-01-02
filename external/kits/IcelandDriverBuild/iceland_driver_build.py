# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Shared compiler, Mach-O late-init, ABI diversity, and archive helpers for iceland YouNiXNU components."""
import hashlib
import json
import os
import shutil
import struct
import subprocess
from pathlib import Path


def require(cond, msg):
    if not cond:
        raise SystemExit(f'FATAL: {msg}')


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(cmd, **kw):
    res = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
    if res.returncode != 0:
        raise SystemExit(f'Command failed ({res.returncode}): {" ".join(map(str, cmd))}\n{res.stdout[-6000:]}')
    return res.stdout


def find_objcopy() -> str:
    return shutil.which('llvm-objcopy') or '/opt/unixnu-linux/llvm/bin/llvm-objcopy'


def move_text_const_to_data_const(obj_path: Path):
    """Move plain S_REGULAR __TEXT,__const into read-only __DATA_CONST,__const to preserve __PRELINK_TEXT budget."""
    if not obj_path.is_file():
        return
    data = bytearray(obj_path.read_bytes())
    if len(data) < 32 or struct.unpack_from('<I', data, 0)[0] != 0xfeedfacf:
        return
    ncmds = struct.unpack_from('<I', data, 16)[0]
    off = 32
    text_const_offs = []
    has_data_const = False
    for _ in range(ncmds):
        cmd, sz = struct.unpack_from('<II', data, off)
        if cmd == 0x19:  # LC_SEGMENT_64
            nsects = struct.unpack_from('<I', data, off + 64)[0]
            so = off + 72
            for _ in range(nsects):
                sn = data[so:so + 16].rstrip(b'\0')
                sg = data[so + 16:so + 32].rstrip(b'\0')
                flags = struct.unpack_from('<I', data, so + 64)[0]
                if sg == b'__DATA_CONST' and sn == b'__const':
                    has_data_const = True
                elif sg == b'__TEXT' and sn == b'__const' and flags == 0:
                    text_const_offs.append(so)
                so += 80
        off += sz
    if not has_data_const and text_const_offs:
        for so in text_const_offs:
            data[so + 16:so + 32] = b'__DATA_CONST\x00\x00\x00\x00'
        obj_path.write_bytes(data)


def globalize_macho_symbol(obj_path: Path, sym_name: str):
    """Set N_EXT on a Mach-O 64-bit relocatable object symbol and update LC_DYSYMTAB + relocs if present."""
    data = bytearray(obj_path.read_bytes())
    magic, _, _, _, ncmds, _, _, _ = struct.unpack_from('<8I', data, 0)
    assert magic == 0xfeedfacf, f'Not 64-bit Mach-O: {obj_path}'
    off = 32
    symtab_off = dysymtab_off = None
    sections = []
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from('<II', data, off)
        if cmd == 0x19:
            nsects = struct.unpack_from('<I', data, off + 64)[0]
            sect_off = off + 72
            for _ in range(nsects):
                reloff, nreloc = struct.unpack_from('<II', data, sect_off + 56)
                sections.append((reloff, nreloc))
                sect_off += 80
        elif cmd == 0x02:
            symtab_off = off
        elif cmd == 0x0b:
            dysymtab_off = off
        off += cmdsize
    assert symtab_off is not None, f'No LC_SYMTAB in {obj_path}'
    symoff, nsyms, stroff, strsize = struct.unpack_from('<4I', data, symtab_off + 8)
    target_idx = None
    for i in range(nsyms):
        n_strx, n_type, _, _, _ = struct.unpack_from('<IBBHQ', data, symoff + i * 16)
        end = data.find(b'\0', stroff + n_strx, stroff + strsize)
        name = data[stroff + n_strx:end].decode('ascii', 'replace')
        if name == sym_name:
            target_idx = i
            data[symoff + i * 16 + 4] = n_type | 0x01
            break
    if target_idx is None:
        raise SystemExit(f'Symbol {sym_name} not found in {obj_path}')
    if dysymtab_off is not None:
        ilocalsym, nlocalsym, iextdefsym, nextdefsym = struct.unpack_from('<4I', data, dysymtab_off + 8)
        if ilocalsym <= target_idx < ilocalsym + nlocalsym and iextdefsym == ilocalsym + nlocalsym:
            swap_idx = ilocalsym + nlocalsym - 1
            if target_idx != swap_idx:
                a_off = symoff + target_idx * 16
                b_off = symoff + swap_idx * 16
                tmp = bytes(data[a_off:a_off + 16])
                data[a_off:a_off + 16] = data[b_off:b_off + 16]
                data[b_off:b_off + 16] = tmp
                for reloff, nreloc in sections:
                    for r in range(nreloc):
                        ro = reloff + r * 8
                        _, info = struct.unpack_from('<II', data, ro)
                        if (info >> 27) & 1:
                            snum = info & 0xffffff
                            if snum == target_idx:
                                struct.pack_into('<I', data, ro + 4, (info & ~0xffffff) | swap_idx)
                            elif snum == swap_idx:
                                struct.pack_into('<I', data, ro + 4, (info & ~0xffffff) | target_idx)
            struct.pack_into('<4I', data, dysymtab_off + 8, ilocalsym, nlocalsym - 1, iextdefsym - 1, nextdefsym + 1)
    obj_path.write_bytes(data)


def make_late(objcopy: str, src_o: Path, late_o: Path, src_filename: str):
    run([objcopy, '--remove-section=__DATA,__mod_init_func', str(src_o), str(late_o)])
    globalize_macho_symbol(late_o, f'__GLOBAL__sub_I_{src_filename}')


def discriminator(name: str) -> int:
    """clang ptrauth_string_discriminator: SipHash-2-4 with Apple fixed key, mod 0xffff + 1."""
    mask = (1 << 64) - 1
    rotl = lambda x, b: ((x << b) | (x >> (64 - b))) & mask  # noqa: E731
    key = bytes([0xb5, 0xd4, 0xc9, 0xeb, 0x79, 0x10, 0x4a, 0x79, 0x6f, 0xec, 0x8b, 0x1b, 0x42, 0x87, 0x81, 0xd4])
    k0, k1 = struct.unpack('<2Q', key)
    v = [0x736f6d6570736575 ^ k0, 0x646f72616e646f6d ^ k1, 0x6c7967656e657261 ^ k0, 0x7465646279746573 ^ k1]

    def rounds(n):
        for _ in range(n):
            v[0] = (v[0] + v[1]) & mask; v[1] = rotl(v[1], 13) ^ v[0]; v[0] = rotl(v[0], 32)
            v[2] = (v[2] + v[3]) & mask; v[3] = rotl(v[3], 16) ^ v[2]
            v[0] = (v[0] + v[3]) & mask; v[3] = rotl(v[3], 21) ^ v[0]
            v[2] = (v[2] + v[1]) & mask; v[1] = rotl(v[1], 17) ^ v[2]; v[2] = rotl(v[2], 32)

    data = name.encode()
    full = len(data) & ~7
    for i in range(0, full, 8):
        m = struct.unpack_from('<Q', data, i)[0]
        v[3] ^= m; rounds(2); v[0] ^= m
    b = (len(data) << 56) & mask
    for i, c in enumerate(data[full:]):
        b |= c << (8 * i)
    v[3] ^= b; rounds(2); v[0] ^= b; v[2] ^= 0xff; rounds(4)
    return (v[0] ^ v[1] ^ v[2] ^ v[3]) % 0xffff + 1


def macho(data: bytes):
    magic, cpu, _, _, count = struct.unpack_from('<5I', data)
    require(magic == 0xfeedfacf and cpu == 0x100000c, 'arm64 Mach-O object expected')
    commands, segments, offset = [], [], 32
    for _ in range(count):
        command, size = struct.unpack_from('<2I', data, offset)
        commands.append((command, offset, size))
        if command == 0x19:
            nsects = struct.unpack_from('<I', data, offset + 64)[0]
            sections = []
            for i in range(nsects):
                at = offset + 72 + 80 * i
                va, length, fileoff = struct.unpack_from('<QQI', data, at + 32)
                sections.append({'name': data[at:at + 16].rstrip(b'\0').decode(),
                                 'va': va, 'size': length, 'fileoff': fileoff, 'command_offset': at})
            segments.append({'sections': sections})
        offset += size
    return {'commands': commands, 'segments': segments}


def object_symbols(data: bytes):
    st = next(p for c, p, _ in macho(data)['commands'] if c == 2)
    sy, count, strings, _ = struct.unpack_from('<4I', data, st + 8)
    found = []
    for i in range(count):
        ix, kind, _, _, va = struct.unpack_from('<IBBHQ', data, sy + i * 16)
        found.append((data[strings + ix:data.index(b'\0', strings + ix)].decode(), va, kind))
    return found


def object_vtable(data: bytes, found, name: str, count: int):
    va = next(v for n, v, _ in found if n == name)
    entries = {}
    for segment in macho(data)['segments']:
        for sec in segment['sections']:
            if sec['va'] <= va < sec['va'] + sec['size']:
                ro, rc = struct.unpack_from('<2I', data, sec['command_offset'] + 56)
                for i in range(rc):
                    offset, bits = struct.unpack_from('<2I', data, ro + i * 8)
                    if (bits >> 27) & 1 and ((bits >> 25) & 3) == 3 and (bits >> 28) == 11:
                        entries[sec['va'] + offset] = (found[bits & 0xffffff][0],
                                                       struct.unpack_from('<Q', data, sec['fileoff'] + offset)[0])
    return [entries.get(va + 16 + i * 8) for i in range(count)]




def make_compilers(tree: Path):
    recipe_path = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/iokit/DEVELOPMENT/IOPlatformExpert.cpo.json'
    c_recipe_path = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/startup.o.json'
    rec = json.loads(recipe_path.read_text().strip().rstrip(','))
    c_rec = json.loads(c_recipe_path.read_text().strip().rstrip(','))
    clang_bin = rec['arguments'][0]
    sdk = ''
    triple = ''
    asm_base = [clang_bin]
    for idx, tok in enumerate(rec['arguments']):
        if tok in ('-target', '-isysroot', '-arch') and idx + 1 < len(rec['arguments']):
            asm_base += [tok, rec['arguments'][idx + 1]]
            if tok == '-isysroot':
                sdk = rec['arguments'][idx + 1]
            elif tok == '-target':
                triple = rec['arguments'][idx + 1]
        elif tok.startswith('--target='):
            asm_base.append(tok)
            triple = tok.split('=', 1)[1]

    def compile_c(src: Path, dst: Path, extra=()):
        cmd, argv, i = [], c_rec['arguments'], 0
        while i < len(argv):
            val = argv[i]
            if val == c_rec['file']:
                cmd.append(str(src))
            elif val == '-o':
                cmd += ['-o', str(dst)]
                i += 1
            elif val in ('-MF', '-MT', '-MQ', '-MJ'):
                i += 1
            elif val in ('-MD', '-MMD', '-MP'):
                pass
            elif val == '-Xclang' and argv[i + 1].startswith('-W'):
                i += 1
            elif not val.startswith('-W'):
                cmd.append(val)
            i += 1
        cmd += ['-Oz', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter',
                '-Wno-missing-designated-field-initializers', '-Wno-unused-but-set-global',
                '-I', str(tree / '.cache/xnu-work/osfmk'), *extra]
        run(cmd, cwd=c_rec['directory'])

    def compile_cpp(src: Path, dst: Path, extra=()):
        cmd, argv, i = [], rec['arguments'], 0
        while i < len(argv):
            val = argv[i]
            if val == rec['file']:
                cmd.append(str(src))
            elif val == '-o':
                cmd += ['-o', str(dst)]
                i += 1
            elif val in ('-MF', '-MT', '-MQ', '-MJ'):
                i += 1
            elif val in ('-MD', '-MMD', '-MP'):
                pass
            elif val == '-Xclang' and argv[i + 1].startswith('-W'):
                i += 1
            elif not val.startswith('-W'):
                cmd.append(val)
            i += 1
        cmd += ['-Oz', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-Wno-unnecessary-virtual-specifier',
                '-Wno-c99-designator', '-Wno-reorder-init-list', '-Wno-deprecated-enum-enum-conversion',
                '-Wno-missing-designated-field-initializers', '-Wno-unused-but-set-global',
                '-I', str(tree / '.cache/xnu-work/osfmk'), *extra]
        run(cmd, cwd=rec['directory'])

    def assemble(src_s: Path, dst_o: Path):
        run([*asm_base, '-c', str(src_s), '-o', str(dst_o)])

    return {
        'rec': rec,
        'c_rec': c_rec,
        'sdk': sdk,
        'triple': triple,
        'objcopy': find_objcopy(),
        'compile_c': compile_c,
        'compile_cpp': compile_cpp,
        'assemble': assemble,
    }


def archive_objects(archive: Path, objects: list[Path]):
    archive.parent.mkdir(parents=True, exist_ok=True)
    archive.unlink(missing_ok=True)
    run(['xcrun', 'ar', 'rcs', str(archive), *map(str, objects)])
