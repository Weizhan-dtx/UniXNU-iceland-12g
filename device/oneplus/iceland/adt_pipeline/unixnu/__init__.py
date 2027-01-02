# SPDX-License-Identifier: BSD-2-Clause-Patent
from pathlib import Path
_UPSTREAM_PKG = str(Path(__file__).resolve().parents[5] / 'external/unixnu/scripts/unixnu')
if _UPSTREAM_PKG not in __path__:
    __path__.append(_UPSTREAM_PKG)
