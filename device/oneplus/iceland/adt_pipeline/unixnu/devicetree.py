# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Wrap upstream external/unixnu/scripts/unixnu/devicetree.py to emit AAPL,phandle.

macOS IODTMapInterruptsSharing() resolves interrupt-parent via AAPL,phandle;
without it, IODTFindInterruptParent returns NULL and IODTGetICellCounts crashes.
"""
from pathlib import Path
import importlib.util
import sys

_UPSTREAM = Path(__file__).resolve().parents[5] / 'external/unixnu/scripts/unixnu/devicetree.py'
_OLD_SCRIPTS = str(_UPSTREAM.parents[1])
if _OLD_SCRIPTS not in sys.path:
    sys.path.append(_OLD_SCRIPTS)

_src = _UPSTREAM.read_text(encoding='utf-8')
_old = "            properties.append((key, struct.pack('<I', entry.scalar(key))))"
_new = (
    "            packed = struct.pack('<I', entry.scalar(key))\n"
    "            properties.append((key, packed))\n"
    "            if key == 'phandle':\n"
    "                properties.append(('AAPL,phandle', packed))"
)
if _old not in _src:
    raise RuntimeError(f"Expected U32 phandle line not found in {_UPSTREAM}")
_src = _src.replace(_old, _new, 1)
exec(compile(_src, str(_UPSTREAM), 'exec'), globals())
