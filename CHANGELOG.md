# Changelog

<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->

## v0.5 — 2027-01-02

OnePlus Pad 3 Pro（`OPD2513` / `iceland` / `SM8850P`）YouNiXNU 新架构首个带标签的纯源码公开版本（macOS 27.3 / `26C5035r` / `arm64e` / `VM16K` / 约 15 GiB 可用内存）。

### 2026-12-31｜稳定性基线、调度与 GPU 管线优化
- 固化 Iris VPU 修复稳定基线，保留原扬声器低音轻微增强 EQ 配置。
- 完成并验证 `sched1`–`sched6` 调度优化：解锁真实 `dom1` Prime `4.608 GHz` OPP、独立 CPU `MC4` / `SH5` / `ACV` BCM 投票、`Mode 3` 平滑阶梯温墙、`vsync-pace` 软件节拍（默认关闭引发 `90 Hz` underrun 的合成 VFP，切刷固定 `effMode=3` 双 DSI 同步锁存）、`144 Hz` 触控 `move_ms=6`（`2 ms` 按住轮询）与 `DispSwaps` / `VsyncPaceHz` / `DfpsIdle` 遥测。
- `NativeMetal` GPU 管线优化（`sched7`–`sched10`）：移除默认自动 `1-tile GMEM` 误选、`ib_writer.cpp` 去重 `CCU/VPC` 模式切换写入、合入 Mesa `85fda` `ir3` 优化（[ye3912](https://github.com/ye3912)，`NativeMetal#154`）与 `air-to-nir` 对齐/数学化简（[InSnh-Gd](https://github.com/InSnh-Gd)，`NativeMetal#163`）。

### 2027-01-01｜YouNiXNU 新架构迁移与实机修复
- 完成 `OPD2513` 设备树迁移（`device/oneplus/iceland`）并拆解验证 **14 个独立 YouNiXNU 板级组件**（`IcelandDriverBuild`、`IcelandStorage`、`Adreno840`、`IcelandDisplay`、`IcelandTouch`、`IcelandUsb`、`IcelandAudio`、`IcelandWifi`、`IcelandBluetooth`、`IcelandPogo`、`IcelandPower`、`IcelandAcm`、`IcelandIris`、`IcelandCamera`）。
- `IcelandWifi` 新增 `build_ath12k.py`，改为从源码编译全部 125 个 `Ath12kWifi` 对象；合入 `UniXNU#482`（[Jelly10086](https://github.com/Jelly10086)）`--fc-manifest` 支持。
- 修复电源键无法睡眠（恢复 `IOWorkLoop` `arm64e` PTMF 修复）。
- 修复 Safari `WebKit.GPU` 卡死（`IcelandIris` 内嵌 `VtHost.cpp` `teardownAndDrop` / `dropOutstanding`）。
- 修复 QQ / ANGLE 部分按钮缺失与闪屏（`CST_CODE_INLINEASM*` 与 `UBWC_4`/`UBWC_4_MIP` 视图尺寸校验）。
- 修复 Chrome 159 WebGL2（`NativeAdrenoMetalV2.mm` 默认关闭 `UBWC_4_MIP`，支持环境变量 `NATIVE_METAL_ENABLE_UBWC_MIP=1` 单独覆盖）。
- 实机安装并可用原生 ARM64 Steam。

### 2027-01-02｜公开仓发布、工具补全、合入调度与 `gpu-bundle-system` 修复
- 发布严格零二进制公开仓 `YouNiXNU-iceland-public`（纯 UTF-8 文本，0 二进制 / 软链接 / 子模块）。
- 补齐 9 个纯文本辅助脚本与 1 个手动触发工作流模板（`setup_workspace.sh`、`check_env.py`、`check_partition_lba.py`、`extract_opd2513_fw.py`、`build_mesa_ir3_macos27.py`、`build_nativemetal_bundle.py`、`tbd_to_stub_dylibs.py`、`update_bootimg_trustcache.py`、`repack_l5_bootimg.py`、`templates/generate-data-seed.yml`）。
- 补全面向非开发者的 `[!CAUTION]` 提示、5 条安全红线与 12 步 AI 执行清单（`INSTALL.md`）。
- 将 `sched1`–`sched6` 已验证子集正式补合入新架构仓库（`cfb99e421f`），通过 `m -j16 kernel` 编译预链接并完成真机复测（`4.608 GHz` / `MC4/SH5/ACV` BCM / `vsync-pace` / `move_ms=6` / `VPU` / `PSCI` 全部正常）。
- 新增根级 [LICENSE](LICENSE)（`BSD-2-Clause-Patent` + 第三方子目录许可说明）、[CREDITS.md](CREDITS.md) 致谢表与 [COMMUNITY_RULES.md](COMMUNITY_RULES.md)（整理自 `YouNiXNU/docs` 与 `release-policy.toml`）。
- 移除 `device/oneplus/iceland/BoardConfig.toml` 中的 `gpu-bundle-system=1`（`bb352a57a5`）并真机复测通过：去掉 `/System/Library/Extensions` union 与 `/private/var/ngpu/no-bundles` 遮盖后，依赖 `macos-gpu-bundles-sandbox-map.patch`，`WindowServer`、`Safari`（`WebKit.GPU`）、`Chrome`（`Aperitif Helper`）与 `QQ` 均直接从 `/Library/GPUBundles/NativeAdrenoMetal.bundle` 加载成功，0 条沙盒拒绝。
- 旧仓 `UniXNU-iceland` 主线及 fork README 已补充迁移公告。

### 说明与安全提醒
- **暂不提供 Apple 服务**（不含 Apple ID / iCloud / Apple Music 等在线联网组件）。
- 编译链仍依赖 `legacy_adapter`；源码编 `ath12k` 新内核待单独上机验证。
- OPPO Pad 5 Pro 晚些同步。
- **安全红线**：严禁盲目 `fastboot flash` 引导/关键分区或 `userdata`、严禁乱切槽位、严禁照抄他人 GPT LBA、严禁让 AI 无人值守执行刷写命令；测试与日常引导仅允许使用 `fastboot -s <序列号> boot <boot.img>`。
