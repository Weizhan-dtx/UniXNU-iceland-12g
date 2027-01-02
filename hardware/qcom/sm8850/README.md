# UniXNU-sm8850-common

Shared Qualcomm SM8850P (`canoe` / `kaanapali`, Snapdragon 8 Elite Gen 5) SoC support repository for UniXNU (Format 2).

All register bases, CPU MPIDRs, GICv3, apps-SMMU, UFS 4.1 (`ufshc@1d84000` / `ufsphy_mem@1d80000`), watchdog (`qcom,wdt@17600000`), GCC (`0x100000`) and Adreno 840v2 (`0x3d00000`, `0x44050a01`) entries are verified from live `OPD2513` (`OP6547L1`) hardware captures (`evidence/phase0/live.dts` and `iomem.txt`).
