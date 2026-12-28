# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Unify C-ABI callback function-pointer ptrauth schemas across C and C++ TUs.

On arm64e with -fptrauth-calls, Clang signs unannotated C function pointers with
key ASIA and discriminator 0 (`paciza` / `blraaz`), whereas C++ function pointers
default to a type-hash discriminator (`pacia` with type hash / `blraa`). Pure C
kits (ArmSmmu4K, AdrenoFirmware, QcomGeniSpi, QcomIris, UniXNU-sheng C helpers)
whose callback struct fields or callback parameters are filled by C++ drivers
therefore fail IA-key authentication when the C side calls through `blraaz`.

Adding `__ptrauth(0, 0, 0)` (key ASIA=0, no address diversity, additional
discriminator=0) to the shared header declarators forces BOTH C and C++ to sign
and authenticate these pointers with key ASIA + discriminator 0. Pointer width,
struct layout/alignment and symbol linkage are unchanged, and the rewrite is
idempotent on disk so every later translation unit sees identical field types.
"""
import re
from pathlib import Path

# Matches `(*name)` immediately followed by `(` (an optional whitespace gap),
# i.e. function-pointer declarators in struct fields, typedefs and parameters.
# Dereferences such as `(*at)` or casts `(*)(...)` do not match.
_DECL_RE = re.compile(r'\(\s*\*\s*(?!__ptrauth\b)([A-Za-z_]\w*)\s*\)(?=\s*\()')


def _annotate_text(text: str):
    out = []
    last = 0
    count = 0
    for m in _DECL_RE.finditer(text):
        # Leave `extern ... (*name)(...)` global function-pointer variables alone.
        line_start = text.rfind('\n', 0, m.start()) + 1
        if text[line_start:m.start()].lstrip().startswith('extern '):
            continue
        out.append(text[last:m.start()])
        out.append(f'(* __ptrauth(0, 0, 0) {m.group(1)})')
        last = m.end()
        count += 1
    if not count:
        return text, 0
    out.append(text[last:])
    return ''.join(out), count


def annotate_c_abi_headers(dirs, label='c-abi'):
    """Annotate `*.h` files directly inside each existing directory in `dirs`."""
    seen = set()
    changed_files = 0
    total = 0
    for raw_dir in dirs:
        if not raw_dir:
            continue
        d = Path(raw_dir)
        if not d.is_dir():
            continue
        key = str(d.resolve())
        if key in seen:
            continue
        seen.add(key)
        for hdr in sorted(d.glob('*.h')):
            if not hdr.is_file():
                continue
            text = hdr.read_text(encoding='utf-8')
            new_text, n = _annotate_text(text)
            if n:
                hdr.write_text(new_text, encoding='utf-8')
                changed_files += 1
                total += n
    print(f'[ptrauth-c-abi] {label}: annotated {total} callback declarators in {changed_files} headers '
          f'({len(seen)} dirs scanned)', flush=True)
    return total
