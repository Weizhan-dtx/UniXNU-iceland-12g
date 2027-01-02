# YouNiXNU-iceland-public

<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->

**当前版本：`v0.5`**（见 [VERSION](VERSION) 与 [CHANGELOG.md](CHANGELOG.md)）

面向群友分享的 **OnePlus Pad 3 Pro（`OPD2513` / `iceland` / `SM8850P`）YouNiXNU 新架构纯源码仓库**。

> **重要声明**
> - **零二进制**：不包含任何 `.img`、`.bin`、`.elf`、`.so`、`.dylib`、`.o`、`.a`、`.macho`、`.fw`、`.tlv`、`.mbn`、`.ipsw`、`.kext`、`.bundle`、`.plist` 等二进制或闭源资产。
> - **暂不提供 Apple 服务**：已彻底剔除 Apple ID、iCloud、Anisette、APNs、NAC、IDS、AirDrop、Apple Music 在线桥接（`music-bridge`）、CoreFP / FairPlay 辅助程序与相关内核注入/隐藏补丁（包括 `vmm-hide=appleid` 启动参数与 `owner-compat-inject.patch`）。
> - **仅包含本地离线启动与硬件驱动架构源码**：14 个独立组件化的 YouNiXNU 板级驱动仓库源码、`device/oneplus/iceland` 配置与 XNU 补丁、`hardware/qcom/sm8850`、`NativeMetal` 源码修复补丁，以及 L5 `boot.img` 打包脚本。
> - **社区规则、致谢与许可**：详见 [COMMUNITY_RULES.md](COMMUNITY_RULES.md)（整理自 [YouNiXNU/docs](https://github.com/YouNiXNU/docs) 与 [release-policy.toml](https://github.com/YouNiXNU/manifest/blob/main/release-policy.toml)）、[CREDITS.md](CREDITS.md) 与 [LICENSE](LICENSE)（`BSD-2-Clause-Patent`，子目录及上游组件保留各自原许可）。

> [!CAUTION]
> **给普通群成员 / 非开发者必读（请先看完再决定是否动手）**
> - 本仓库是**纯源码新架构**（不含现成 `boot.img`、不含系统镜像、不含原厂固件、暂不提供 Apple 服务），**不是一键刷机包**。
> - 如果你没有 Linux/WSL2、Android Root/Fastboot 经验，或无法自行准备工具链、SDK、Mesa 静态库与原厂固件，**请先围观，不要直接把本文档丢给 AI 无人值守执行部署与分区！**
>
> **绝对不可触碰的安全红线**
> 1. **严禁乱切槽位**：不要随意执行 `fastboot set_active a` / `fastboot set_active b` 或在未确认目标槽位可正常启动时切换 A/B 槽位；始终记清并保留原厂正常的 `current-slot`。
> 2. **严禁 `fastboot flash` 引导与关键分区**：绝对禁止执行 `fastboot flash boot_a`、`fastboot flash boot_b`、`init_boot`、`vendor_boot`、`dtbo`、`vbmeta` 等覆盖原厂分区的命令；测试和日常启动 macOS **只允许**使用 `fastboot -s <设备序列号> boot <boot.img>` 做 **RAM 临时引导**。
> 3. **严禁刷错 `userdata`**：`userdata-root.img` **只能**写入新建的独立 **`unixnu`** 分区，绝对禁止执行 `fastboot flash userdata ...`（会清空整个 Android 数据）。
> 4. **严禁照抄 LBA、严禁乱改 `sde` / GPT、严禁加 `data-reset=1`**：动手前必须先备份全部个人数据与原厂 `boot`/`init_boot`/`vendor_boot`/`dtbo`/`gpt_sda..sdf.bin`。
> 5. **严禁让 AI 无人值守执行高危命令**：任何涉及 `fastboot flash`、`fastboot set_active`、`f2fs-shrink`、`gpt.py` / `sgdisk` 的操作，必须由人逐字核对设备序列号、槽位和分区名后再执行。


## 目录结构

| 路径 | 说明 |
| --- | --- |
| `device/oneplus/iceland/` | 板级配置（`BoardConfig.toml`、`products.toml`、`device.toml`）、DTS、ADT 配置、`local_manifests/`、XNU 12377 设备补丁（19 个，已剔除 `vmm-hide=appleid`） |
| `hardware/qcom/sm8850/` | SM8850P 公共平台源码与设备树定义 |
| `external/kits/IcelandDriverBuild/` | 14 个独立板级组件共用的构建工具包 |
| `external/kits/XnuPrelink/` | XNU prelink 工具包 |
| `external/drivers/` | 13 个 `iceland` 独立驱动组件 + `NativeMetal`（含 QQ/ANGLE 与 Chrome 159 WebGL 修复）+ 本地离线 `SoftwareAES` / `AppleKeyStoreState` 兼容桩 |
| `external/unixnu/components.toml` | 注册 14 个 `iceland` 独立组件的清单 |
| `external/unixnu/patches/` | `macos27` 与 `xnu-12377` 基础补丁（已剔除 `owner-compat-inject`、`iokit-fairplay-uc-call-report`、`macos-vmm-present-proc-filter`） |
| `external/unixnu/scripts/` | 离线启动运行时辅助脚本（已剔除 `apple-auth-compat`、`music-bridge`、`corefp-helper`、`ids-compat`、`airdrop-compat`、`gate0-music-fairplay-smoke.py`） |
| `external/unixnu-iceland/` | 原板级参考包与历史补丁（已剔除 `music-bridge`、`iceland-music-bridge-inject.patch`、`iceland-vmm-hide-appleid.patch`） |
| `external/unixnu-sheng/` | 上游 `sheng` 驱动源码参考（`IcelandWifi` 的 125 个 `Ath12kWifi` 目标文件由此目录从源码编译） |
| `tools/` | 9 个纯文本辅助脚本（`setup_workspace.sh`、`check_env.py`、`check_partition_lba.py`、`build_mesa_ir3_macos27.py`、`extract_opd2513_fw.py`、`build_nativemetal_bundle.py`、`tbd_to_stub_dylibs.py`、`update_bootimg_trustcache.py`、`repack_l5_bootimg.py`） |
| `templates/generate-data-seed.yml` | 纯文本 GitHub Actions 模板：供没有真 Mac 的用户在**自己的私有仓库**手动触发生成 `data.dbr` |
| `INSTALL.md` | 完整环境准备、编译、打包、安全引导与 12 步 AI 执行清单 |
| `CREDITS.md` | 完整致谢与来源/PR 归属表 |
| `COMMUNITY_RULES.md` | YouNiXNU 官方社区规则、L1–L4 验证、零二进制与安全规范 |
| `LICENSE` | 根级许可证（`BSD-2-Clause-Patent`）与第三方子目录许可说明 |
| `VERSION` / `CHANGELOG.md` | 当前版本号（`0.5`）与更新日志 |

## 已包含的核心功能与修复

- **14 个独立 YouNiXNU 板级组件**（全部通过 `external/unixnu/components.toml` 与 `device/oneplus/iceland/products.toml` 集成）：
  - Kit：`IcelandDriverBuild`
  - 驱动：`IcelandStorage`、`Adreno840`、`IcelandDisplay`、`IcelandTouch`、`IcelandUsb`、`IcelandAudio`、`IcelandWifi`、`IcelandBluetooth`、`IcelandPogo`、`IcelandPower`、`IcelandAcm`、`IcelandIris`、`IcelandCamera`
- **CPU / GPU / 触控调度与热控（合入 `sched1`–`sched6` 已验证子集）**：
  - 解锁真实 `dom1` Prime `4.608 GHz` OPP、独立 CPU `MC4` / `SH5` / `ACV` BCM 投票、`Mode 3` 平滑阶梯温墙（CPU `97/99.5/101.5°C`、硬墙 `104.0°C`；GPU 解除 `cEmerg` 误限至 `104.5°C` 保留 GPU/电池温控）、`vsync-pace` 软件节拍（默认关闭触发 `90 Hz` underrun 的合成 VFP，切刷固定 `effMode=3` 双 DSI 同步锁存）、`144 Hz` 触控 `move_ms=6`（`2 ms` 按住轮询）与 `DispSwaps` / `PerfMode` / `DfpsIdle` 遥测。
  - 调度与温控思路借鉴自 [mzakamin-hub/UniXNU-iceland](https://github.com/mzakamin-hub/UniXNU-iceland)（`8f9ca28`）与 [wanwei1028/UniXNU-infiniti](https://github.com/wanwei1028/UniXNU-infiniti)，详见 [CREDITS.md](CREDITS.md)。
- **GPU 渲染管线与浏览器/应用修复（含 `sched7`–`sched10` 与 PR `#154`/`#163`/`#482`）**：
  - `NativeMetal` 移除默认 `1-tile GMEM` 自动误选、`ib_writer.cpp` 去重 `CCU/VPC` 模式切换、通用 Mesa `85fda` `ir3` 优化（[ye3912](https://github.com/ye3912)）、`air-to-nir` 数学化简（[InSnh-Gd](https://github.com/InSnh-Gd)）。
  - **Safari `WebKit.GPU` 卡死修复**：`IcelandIris` 内嵌 `VtHost.cpp` 的 `teardownAndDrop` / `dropOutstanding` 修复。
  - **QQ / ANGLE GPU 渲染修复**：`NativeMetal` 包含 `CST_CODE_INLINEASM*` 与 `UBWC_4`/`UBWC_4_MIP` `newTextureView` 视图尺寸校验。
  - **Chrome 159 WebGL 修复**：`NativeAdrenoMetalV2.mm` 默认关闭 `NM_LAYOUT_UBWC_4_MIP`（避免 `TextureMTL.mm:837` 连续崩溃导致 `--use-gl=disabled`），可通过 `NATIVE_METAL_ENABLE_UBWC_MIP=1` 或 `NATIVE_METAL_DISABLE_UBWC_MIP=0` 显式覆盖。
- **`IcelandWifi` 全源码构建**：`build_ath12k.py` 直接从源码编译全部 125 个 `Ath12kWifi` `.o` 对象，不再依赖预编译对象目录。
- **睡眠修复**：包含 `iceland-platform-sleep.patch` 与 `IcelandPower` 基本睡眠支持。
- **移除 `gpu-bundle-system=1`**：`BoardConfig.toml` 已移除该参数；经真机验证，配合 `macos-gpu-bundles-sandbox-map.patch`，`WindowServer`、`Safari`（`WebKit.GPU`）、`Chrome` 与 `QQ` 均直接从 `/Library/GPUBundles/NativeAdrenoMetal.bundle` 加载成功（0 条沙盒拒绝）。

## 明确剔除的内容

为遵守开源合规与离线纯净原则，本仓库**不含**以下任何内容：

1. 所有二进制文件、闭源固件、Apple `IPSW` / `KernelCache` / `TrustCache` / `kext` / 签名产物。
2. `apple-auth-compat`（含 `anisetted`、`org.unixnu.anisetted.plist`、`macos_nac_relay`、`macos_apns_mint`）。
3. `music-bridge`（`MusicBridge.mm`、`MusicEmeController.mm`、`MusicFairPlayController.mm`）与 `iceland-music-bridge-inject.patch`。
4. `corefp-helper` 与 `gate0-music-fairplay-smoke.py`。
5. `ids-compat`、`airdrop-compat`、`owner-compat-inject.patch`。
6. `iceland-vmm-hide-appleid.patch`、`macos-vmm-present-proc-filter.patch`、`iokit-fairplay-uc-call-report.patch` 以及 `BoardConfig.toml` / `board.toml` 中的 `vmm-hide=appleid`。
7. 个人设备序列号、局域网 IP、账号、令牌、密钥与任何私人信息。

> 说明：`external/drivers/SoftwareAES`、`external/drivers/AppleKeyStoreState` 和 `external/drivers/IcelandAcm` 均为**本地离线**启动所需的软件加解密/密钥状态/凭据管理器桩，不涉及 Apple ID、iCloud 或 Apple Music 在线联网。`external/unixnu-sheng/package/` 中的少数诊断文件名（如 `FairPlayDiagExport.h`、`BootWatchdogPolicy.c`）及 `products.toml` 中保留的预链接列表条目均为上游纯文本引用或系统原有 kext 名称引用，不包含任何苹果私有代码或在线认证组件。

## 致谢与许可

- **完整致谢表**：[CREDITS.md](CREDITS.md) — 感谢 [YouNiXNU](https://github.com/YouNiXNU)、[UniXNU](https://github.com/UniXNU)、[mzakamin-hub](https://github.com/mzakamin-hub/UniXNU-iceland)、[wanwei1028](https://github.com/wanwei1028/UniXNU-infiniti)、[ye3912](https://github.com/ye3912)（`NativeMetal#154`）、[InSnh-Gd](https://github.com/InSnh-Gd)（`NativeMetal#163`）、[Jelly10086](https://github.com/Jelly10086)（`UniXNU#482`）及所有上游开源贡献者。
- **社区规则**：[COMMUNITY_RULES.md](COMMUNITY_RULES.md)
- **许可证**：[LICENSE](LICENSE)（`BSD-2-Clause-Patent`；第三方组件与子目录保留原许可）。

## 快速开始

请直接阅读 [INSTALL.md](INSTALL.md) 按步骤准备外部闭源输入、搭建工具链、编译内核与图形包，并通过 `fastboot boot` 进行安全的 RAM 临时引导。
