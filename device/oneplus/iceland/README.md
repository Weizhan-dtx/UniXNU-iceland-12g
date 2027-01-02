# device/oneplus/iceland

YouNiXNU device tree for **OnePlus Pad 3 Pro** (`OPD2513` / `OP6547L1`, codename `iceland`, Qualcomm `SM8850P` / Adreno 840, 16 GB RAM, 3392×2400 @ 144 Hz).

## Target
- Lunch target: `uni_iceland-macos27-reference`
- OS profile: `macos27` (`macOS 27.3`, `26C5035r`, `arm64e`, VM16K logical / 4 KiB hardware pages)
- SoC platform: `hardware/qcom/sm8850` (`UniXNU-sm8850-common` @ `8ceeee20a1dcbd5d0d148c7148f51c28b6bb2bad`)

## Patch Stack
Applied in explicit order via `patch_series_list` in `products.toml`:
1. `patches/xnu-12377/soc-series.toml` (1 patch: `sm8850-platform-power-hook.patch`; `sm8850-smp-mpidr24.patch` dropped because UCK `45500b36` already carries it)
2. `manifest/profiles/os/patches/macos27.toml` (77 OS patches)
3. `patches/xnu-12377/series.toml` (19 iceland patches: 17 rebased device patches + `iceland-vm16k-2bank-15gb.patch` + `iceland-ssbs2-default.patch`)

## Verification Levels
- L1: `m nothing`
- L2: `m kernel-prep`
- L3: `m dtb`
- L4: `m kernel`
- L5: Standalone RAM-boot image (`fastboot boot`, never `fastboot flash`)
