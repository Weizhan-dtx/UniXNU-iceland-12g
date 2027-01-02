#!/usr/bin/env bash
# SPDX-License-Identifier: BSD-2-Clause-Patent
# Initialize a YouNiXNU OPD2513 (iceland) workspace on Linux/WSL2 ext4 and merge this repo cleanly.
# Pure text / zero binaries. Never overwrites existing Ath12kWifi/out relative symlinks.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WS=""
USE_REPO_TOOL=0
WITH_EXTRAS=0
WITH_UEFI=0
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: setup_workspace.sh --ws <ext4-path> [options]

Options:
  --ws <path>       Target YouNiXNU workspace path (recommended: ~/younixnu-ws, avoid /mnt/* NTFS)
  --use-repo        Initialize base workspace via `repo init -u https://github.com/YouNiXNU/manifest`
                    (default: direct git clone using pinned revisions from YouNiXNU/manifest)
  --with-extras     Also clone UniXNU/NativeMetal (into external/NativeMetal-src) and SM8850 common
  --with-uefi       Also clone Project-Silicium/Mu-Silicium (into external/uefi-iceland-src)
  --dry-run         Print actions without cloning or copying
  -h, --help        Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --ws) WS="$2"; shift 2 ;;
    --use-repo) USE_REPO_TOOL=1; shift ;;
    --with-extras) WITH_EXTRAS=1; shift ;;
    --with-uefi) WITH_UEFI=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown arg: $1" >&2; usage; exit 2 ;;
  esac
done

if [[ -z "$WS" ]]; then
  echo "ERROR: --ws <path> is required." >&2
  usage
  exit 2
fi

if [[ "$WS" == /mnt/* ]]; then
  echo "WARN: '$WS' is under /mnt/* (likely NTFS). Strongly recommend Linux ext4 (e.g. ~/younixnu-ws)." >&2
fi

run() {
  echo "+ $*"
  if [[ "$DRY_RUN" -eq 0 ]]; then
    "$@"
  fi
}

clone_pinned() {
  local url="$1" dest="$2" rev="$3"
  if [[ -e "$dest/.git" ]]; then
    echo "[SKIP] already exists: $dest"
    return 0
  fi
  run mkdir -p "$(dirname "$dest")"
  run git clone "$url" "$dest"
  run git -C "$dest" checkout "$rev"
}

echo "=== Step 1: Base YouNiXNU workspace ($WS) ==="
run mkdir -p "$WS"

if [[ "$USE_REPO_TOOL" -eq 1 ]]; then
  if [[ ! -d "$WS/.repo" ]]; then
    run bash -c "cd '$WS' && repo init -u https://github.com/YouNiXNU/manifest -b main && repo sync -j4"
  else
    echo "[SKIP] .repo already initialized at $WS/.repo"
  fi
else
  # Pinned revisions matching YouNiXNU/manifest default.xml
  clone_pinned "https://github.com/YouNiXNU/build.git"         "$WS/build"           "49ece72b5be466823030396a371de112b147a002"
  clone_pinned "https://github.com/YouNiXNU/kernel_common.git" "$WS/kernel/common"   "829e086c13e38e1e62c42f493cbaf04dc31a3930"
  clone_pinned "https://github.com/UniXNU/UniXNU.git"          "$WS/external/unixnu" "042e974199c8ca7f9af467aee1d818d1f9a3bbd5"
fi

if [[ "$WITH_EXTRAS" -eq 1 ]]; then
  echo "=== Step 2: Optional companion checkouts ==="
  clone_pinned "https://github.com/UniXNU/NativeMetal.git"                  "$WS/external/NativeMetal-src"        "main"
  clone_pinned "https://github.com/zhangxucheng018/UniXNU-sm8850-common.git" "$WS/external/UniXNU-sm8850-common" "8ceeee20a1dcbd5d0d148c7148f51c28b6bb2bad"
fi

if [[ "$WITH_UEFI" -eq 1 ]]; then
  clone_pinned "https://github.com/Project-Silicium/Mu-Silicium.git" "$WS/external/uefi-iceland-src" "main"
fi

echo "=== Step 3: Merge YouNiXNU-iceland-public sources (preserving Ath12kWifi/out symlinks) ==="
run mkdir -p "$WS/device/oneplus" "$WS/hardware/qcom" "$WS/external/kits" "$WS/external/drivers" "$WS/external/unixnu-sheng"
run cp -a "$REPO_DIR/device/oneplus/iceland"          "$WS/device/oneplus/"
run cp -a "$REPO_DIR/hardware/qcom/sm8850"            "$WS/hardware/qcom/"
run cp -a "$REPO_DIR/external/kits/IcelandDriverBuild" "$WS/external/kits/"
run cp -a "$REPO_DIR/external/drivers/"*              "$WS/external/drivers/"
run cp -a "$REPO_DIR/external/unixnu/components.toml" "$WS/external/unixnu/components.toml"
run cp -a "$REPO_DIR/external/unixnu-iceland"         "$WS/external/"
# Use -n (no-clobber) so existing upstream symlinks under Ath12kWifi/out/ are never overwritten
run cp -an "$REPO_DIR/external/unixnu-sheng/"*        "$WS/external/unixnu-sheng/"

echo "=== Step 4: Verify workspace & symlinks ==="
if [[ "$DRY_RUN" -eq 0 ]]; then
  ATH_OUT="$WS/external/unixnu-sheng/drivers/Ath12kWifi/out"
  if [[ -d "$ATH_OUT" ]]; then
    SYM_CNT="$(find "$ATH_OUT" -type l | wc -l)"
    echo "Ath12kWifi/out symlink count: $SYM_CNT (expected: 263)"
    if [[ "$SYM_CNT" -lt 263 ]]; then
      echo "WARN: Ath12kWifi/out has fewer than 263 symlinks. Preserve or restore the upstream symlink tree." >&2
    fi
  fi
  echo "Next steps:"
  echo "  1. Set up cross toolchain: python3 $WS/external/unixnu/scripts/linux/setup-toolchain.py --help"
  echo "  2. Run preflight:          python3 $REPO_DIR/tools/check_env.py --ws $WS --show-upstreams"
  echo "  3. Collect firmware:       python3 $REPO_DIR/tools/extract_opd2513_fw.py --help"
else
  echo "[DRY-RUN] No files were modified."
fi
