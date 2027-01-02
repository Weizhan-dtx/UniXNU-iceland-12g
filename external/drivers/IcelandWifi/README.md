# IcelandWifi

Standalone YouNiXNU driver component for OPD2513 SM8850P Wi-Fi (PCIe0 + WCN786x + SMMU + IcelandWifiNet).
Compiles all 125 `Ath12kWifi` (Linux 7.0 `ath12k` + MHI + QRTR + mac80211 + cfg80211) objects from source inside `build_ath12k.py` (with Peach WCN786x `0x110e` patches applied strictly in the build directory). Optional override: `ICELAND_ATH12K_MODULE_DIR` or `ICELAND_ATH12K_OBJS_DIR`.
