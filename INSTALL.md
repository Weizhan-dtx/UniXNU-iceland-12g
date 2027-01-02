# OnePlus Pad 3 Pro（`OPD2513` / `iceland`）YouNiXNU 公开源码版新架构安装与构建教程

本文档面向开发者与群友提供一套**零二进制、无苹果账户 / iCloud / Apple Music 在线联网组件**的 YouNiXNU 新架构完整构建、首次部署与安全引导指南。

> [!CAUTION]
> **给普通群成员 / 非开发者必读（请先看完再决定是否动手）**
> - 本仓库是**纯源码新架构**（不含现成 `boot.img`、不含系统镜像、不含原厂固件、不含苹果在线服务），**不是一键刷机包**。
> - 如果你没有 Linux/WSL2、Android Root/Fastboot 经验，或无法自行准备工具链、SDK、Mesa 静态库与原厂固件，**请先围观，不要直接把本文档丢给 AI 无人值守执行部署与分区！**
>
> **绝对不可触碰的安全红线**
> 1. **严禁乱切槽位**：不要随意执行 `fastboot set_active a` / `fastboot set_active b` 或在未确认目标槽位可正常启动时切换 A/B 槽位；始终记清并保留原厂正常的 `current-slot`。
> 2. **严禁 `fastboot flash` 引导与关键分区**：绝对禁止执行 `fastboot flash boot_a`、`fastboot flash boot_b`、`init_boot`、`vendor_boot`、`dtbo`、`vbmeta` 等覆盖原厂分区的命令；测试和日常启动 macOS **只允许**使用 `fastboot -s <设备序列号> boot <boot.img>` 做 **RAM 临时引导**。
> 3. **严禁刷错 `userdata`**：`userdata-root.img` **只能**写入新建的独立 **`unixnu`** 分区，绝对禁止执行 `fastboot flash userdata ...`（会清空整个 Android 数据）。
> 4. **严禁照抄 LBA、严禁乱改 `sde` / GPT、严禁加 `data-reset=1`**：动手前必须先备份全部个人数据与原厂 `boot`/`init_boot`/`vendor_boot`/`dtbo`/`gpt_sda..sdf.bin`。
> 5. **严禁让 AI 无人值守执行高危命令**：任何涉及 `fastboot flash`、`fastboot set_active`、`f2fs-shrink`、`gpt.py` / `sgdisk` 的操作，必须由人逐字核对设备序列号、槽位和分区名后再执行。


---

## 零、给 AI 助手的逐步执行协议（如由人监督配合 AI 使用）

> 若用户把本仓库与文档交给 AI 执行，请 AI 严格按以下边界推进，**遇到 `[需人工确认]` 必须暂停等待用户明确确认**：

| 步骤 | 责任方 | 要执行的脚本 / 操作 |
| --- | --- | --- |
| 1. 初始化工作区 | `[AI 可执行]` | `bash tools/setup_workspace.sh --ws ~/younixnu-ws --with-extras --with-uefi` |
| 2. 准备交叉工具链 | `[AI 可执行]` | 运行上游 `external/unixnu/scripts/linux/setup-toolchain.py --help` 并按指引安装至 `/opt/unixnu-linux` |
| 3. 环境与软链体检 | `[AI 可执行]` | `python3 tools/check_env.py --ws ~/younixnu-ws --show-upstreams` |
| 4. 原厂备份与导出固件 | `[需人工确认]` | 先运行 `python3 tools/check_partition_lba.py --show-backup-cmds` 打印只读命令，人工核对 `<SERIAL>` 后执行 |
| 5. 归集与校验固件 | `[AI 可执行]` | `python3 tools/extract_opd2513_fw.py --source-dir ... --out ~/younixnu-ws/inputs` |
| 6. 缩容与创建 `unixnu` 分区 | `[需人工确认]` | 必须由人备份并核对本机 `sgdisk`；再用 `python3 tools/check_partition_lba.py --sgdisk-file ... --board-toml ...` 只读校验 |
| 7. 生成 `data.dbr` 与首次镜像 | `[需人工确认]` | 无真 Mac 可把 `templates/generate-data-seed.yml` 放到**自己私有仓库** `.github/workflows/` 手动触发 |
| 8. 编译 14 组件内核 | `[AI 可执行]` | 导出环境变量后 `lunch uni_iceland-macos27 && m -j16 kernel` |
| 9. 编译 Mesa 静态库与 `NativeAdrenoMetal.bundle` | `[AI 可执行]` | `tools/build_mesa_ir3_macos27.py` → `tools/build_nativemetal_bundle.py` |
| 10. 替换 `trustcache` 与 `kernel.macho` | `[AI 可执行]` | `tools/update_bootimg_trustcache.py` + `tools/repack_l5_bootimg.py` |
| 11. 刷入 `unixnu`（仅首次） | `[需人工确认]` | 仅允许 `fastboot -s <SERIAL> flash unixnu userdata-root.img`（**严禁** `flash userdata`、`flash boot_a/b`、`set_active`） |
| 12. 临时引导与验机 | `[AI 可执行]` | 仅允许 `fastboot -s <SERIAL> boot <boot.img>`，进系统后 SSH 验证 |

---

## 一、适用人群与新旧流程对比

### 先判断你属于哪种情况
- **已有可启动的 macOS 系统 + 老的 L5 `boot.img`**：可直接跳到 **第六、七、九节**，拉取本仓源码编译新内核并替换 `boot.img` 内的 `kernel.macho` 后 `fastboot boot`。
- **空平板从零开始双系统部署**：请先完整阅读 **第三、四、五节** 完成备份、独立分区划分、IPSW/固件自备与首次 `userdata-root.img` / 基础 `boot.img` 构建，再进入 **第六～九节**。

### 与旧版 `UniXNU-iceland`（Format 2）的异同

| 对比项 | 是否与旧版相同 | 说明 |
| --- | --- | --- |
| 启动 / “刷入”方式 | **相同** | 均严禁 `flash boot_a/b`，均使用 `fastboot -s <序列号> boot <boot.img>` RAM 临时引导 |
| 日常更新内核 | **相同** | 均替换 L5 `boot.img` 内的 `kernel.macho` 后临时引导，无需重刷 `16+ GiB` 系统卷 |
| 驱动组织与编译入口 | **已升级** | 拆分为 **14 个独立 YouNiXNU 组件**（`components.toml` + `products.toml`），使用 `lunch uni_iceland-macos27 && m -j16 kernel`；`IcelandWifi` 改为从源码编译全部 125 个 `Ath12kWifi` 对象 |
| 苹果在线服务 | **已剥离** | 不再包含 Apple ID / iCloud / Apple Music 在线桥接 / FairPlay / IDS / AirDrop / `vmm-hide=appleid` |
| 仍未完全组件化的部分 | **过渡阶段** | XNU 底层仍通过 `legacy_adapter` 调用 `build-xnu-4k-baseline.sh`；L5 打包仍用独立脚本；闭源固件需自备；`NativeAdrenoMetal.bundle` 独立编译打包 |

---

## 二、适用硬件与目标系统基线

| 项目 | 规格（不一致时**不可**直接照搬配置） |
| --- | --- |
| 机型 / 代号 | OnePlus Pad 3 Pro（`OPD2513` / `OP6547L1` / `iceland`） |
| SoC / 内存 | Qualcomm `SM8850P`，**16 GB RAM**（12 GB 机型需按本机 DTB 修改内存映射） |
| 存储 | **512 GB UFS 4.1**（4096 B 扇区；不同容量必须按本机分区表重写 `board.toml` LBA） |
| 屏幕 / 触控 | 13.2" `3392×2400` 双 DSI + 华星 `NT36536`（`FW_NT36536_HUAXING.img`） |
| 目标系统 | `macOS 27.3`（`26C5035r`，`arm64e`，4K 内核页） |
| 引导链 | `edk2-uefi` → Android `bootimg v4`（L5 RAM-boot，无 ramdisk，`header_size=1584`） |
| 内核架构 | `xnu-12377`（`xnu-12377.121.6`）+ 14 个独立板级组件 |
| Bootloader 前提 | 已解锁（`unlocked: yes`）；建议 Android 已 Root 便于备份和分区 |

---

## 三、仓库内容与排除项清单

### 已包含（纯源码，`0` 二进制，`0` 符号链接）
- **14 个独立 YouNiXNU 组件**（`external/unixnu/components.toml`）：
  - Kit：`IcelandDriverBuild`
  - 驱动：`IcelandStorage`、`Adreno840`、`IcelandDisplay`、`IcelandTouch`、`IcelandUsb`、`IcelandAudio`、`IcelandWifi`、`IcelandBluetooth`、`IcelandPogo`、`IcelandPower`、`IcelandAcm`、`IcelandIris`、`IcelandCamera`
- **全源码 Wi-Fi 编译**：`IcelandWifi/build_ath12k.py` 直接从 `external/unixnu-sheng/drivers/Ath12kWifi` 编译全部 125 个 `.o` 目标文件。
- **关键修复**：
  - Safari `WebKit.GPU` 死锁修复（`IcelandIris` → `vendor/QcomIris/kernel/VtHost.cpp`：`teardownAndDrop` / `dropOutstanding`）
  - QQ / ANGLE 渲染修复（`NativeMetal`：`CST_CODE_INLINEASM*` + `UBWC_4`/`UBWC_4_MIP` `newTextureView` 尺寸检查）
  - Chrome 159 WebGL 修复（`NativeAdrenoMetalV2.mm`：默认关闭 `NM_LAYOUT_UBWC_4_MIP`；如需临时开启可设 `NATIVE_METAL_ENABLE_UBWC_MIP=1` 或 `NATIVE_METAL_DISABLE_UBWC_MIP=0`）
  - 基本睡眠修复（`iceland-platform-sleep.patch` + `IcelandPower`）
- **纯文本辅助工具（`tools/`，全部零二进制）**：
  - `tools/setup_workspace.sh`：一键初始化 YouNiXNU 工作区（支持 `--use-repo` / 固定提交 `git clone` / `--dry-run`），并无损保护 `Ath12kWifi/out` 软链。
  - `tools/check_env.py`：环境、工具链、14 个组件、`Ath12kWifi` 263 软链、固件及上游仓库地址一键体检。
  - `tools/check_partition_lba.py`：纯只读备份/导出命令模板与 `sgdisk` / `board.toml` LBA 一致性核对。
  - `tools/build_mesa_ir3_macos27.py`：参数化交叉编译 11 个 arm64e Mesa NIR/IR3 静态库（零 Vulkan / Turnip / LLVM）。
  - `templates/generate-data-seed.yml`：纯文本 GitHub Actions 模板（用户自己私有仓库手动触发生成 `data.dbr`）。
  - `tools/extract_opd2513_fw.py`：从用户自备的原厂分区解包目录收集并校验固件到仓库外 `inputs/`（生成 `firmware-manifest.json`）。
  - `tools/build_nativemetal_bundle.py` + `tools/tbd_to_stub_dylibs.py`：参数化交叉编译并 4 KiB 页签名 `NativeAdrenoMetal.bundle`，可选打包 `NGPUADD2` 和 `owner-trust`。
  - `tools/update_bootimg_trustcache.py`：列出或安全替换 L5 `boot.img` 内 `trustcache` v2 模块的 `CDHash`。
  - `tools/repack_l5_bootimg.py`：替换已有 L5 `boot.img` 内的 `kernel.macho` 与可选 `.adt`。

### 已彻底排除（不含）
- 任何二进制文件、固件镜像、预编译 `.o`/`.a`/`.dylib`/`.so`、`.img`、`.plist`、`.pyc`。
- 任何 Apple ID / iCloud / Anisette / APNs / NAC 在线认证组件（`apple-auth-compat`）。
- 任何 Apple Music 在线联网 / Widevine / CoreFP / FairPlay 桥接（`music-bridge`、`corefp-helper`、`iceland-music-bridge-inject.patch`、`gate0-music-fairplay-smoke.py`）。
- 任何 IDS / AirDrop / `owner-compat-inject.patch`、`iceland-vmm-hide-appleid.patch`、`macos-vmm-present-proc-filter.patch`、`iokit-fairplay-uc-call-report.patch` 以及 `vmm-hide=appleid` 启动参数。
- 任何个人序列号、局域网 IP、密码、令牌与密钥。

> 注：`SoftwareAES`、`AppleKeyStoreState`、`IcelandAcm`（`MinimalAppleACM`）仅用于本地离线启动阶段的加解密与密钥状态模拟，不联网、不涉及任何苹果账户。

---

## 四、宿主机环境准备（Linux / WSL2 ext4）

> **注意**：强烈建议在 **WSL2 ext4 文件系统**（如 `~/younixnu-ws`）内构建，切勿放在 `/mnt/c` 或 `/mnt/e` 等 NTFS 挂载路径下，否则会丢失符号链接与权限并大幅拖慢编译。建议预留 **80–100 GB** 可用磁盘空间。

### 1. 基础依赖（Ubuntu 24.04）

```bash
sudo apt update
sudo apt install -y \
  git python3 python3-pip repo build-essential cmake ninja-build meson \
  mtools dosfstools cpio lz4 gzip zstd device-tree-compiler unifdef \
  llvm lld clang flex bison libncurses-dev libssl-dev pkg-config curl unzip
```

### 2. 交叉工具链与 SDK
需要自行准备兼容 `arm64e-apple-ios27.0` / `macosx` 的 Linux 交叉编译工具链，默认布局约定为：
- `UNIXNU_TOOLCHAIN=/opt/unixnu-linux`
  - `$UNIXNU_TOOLCHAIN/CommandLineTools/usr/bin`（`ld`、`strip`、`otool`、`codesign_allocate`、`mig`、`lzfse`）
  - `$UNIXNU_TOOLCHAIN/XcodeDefault.xctoolchain/usr/bin`（必须包含 `iig`）
  - `$UNIXNU_TOOLCHAIN/llvm/bin/clang`（LLVM 24+，支持 `-fptrauth-function-pointer-type-discrimination`）
- 可直接查看并运行上游 `UniXNU` 提供的工具链安装脚本（在执行完 `tools/setup_workspace.sh` 后位于工作区内）：
  ```bash
  python3 ~/younixnu-ws/external/unixnu/scripts/linux/setup-toolchain.py --help
  ```
- `ICELAND_MACOS_SDK=/path/to/MacOSX26.1.sdk`（你本地合法获取的 macOS SDK 路径）
- 11 个 arm64e Mesa NIR/IR3 静态库（供 `NativeMetal` 使用，零 Vulkan / Turnip / LLVM）：
  ```bash
  python3 tools/build_mesa_ir3_macos27.py \
    --mesa-src /path/to/mesa-work \
    --out ~/unixnu-out/mesa-ir3-macos27 \
    --sdk "$ICELAND_MACOS_SDK" \
    --toolchain /opt/unixnu-linux
  ```
- 如需自行重编 `NativeAdrenoMetal.bundle`，还需准备 Rust 工具链（`cargo`、`aarch64-apple-darwin` target）与 Mesa IR3 静态库构建环境。

### 3. 刷机端工具
- Windows / Linux 上的 `adb` 与 `fastboot`（Android Platform Tools），强烈建议使用 **USB 3.x** 接口与数据线。

---

## 五、首次双系统部署（从空平板到第一次进入 macOS）

> 如果你的平板**已经**部署好 `unixnu` 分区并持有可用的基础 L5 `boot.img`，可直接跳过本节进入第六节。

### 1. 阶段 0：全套原厂备份与回退验证（不可跳过）
可先用只读脚本打印完整的备份与固件导出命令模板（不会修改设备）：
```bash
python3 /path/to/YouNiXNU-iceland-public/tools/check_partition_lba.py --show-backup-cmds
```

1. 在 Android 下备份关键分区与全部 LUN GPT（并保存 `SHA256SUMS.txt`）：
   - `boot_a.img`、`boot_b.img`、`dtbo_a.img`、`dtbo_b.img`、`init_boot_a.img`、`init_boot_b.img`、`vendor_boot_a.img`、`vendor_boot_b.img`
   - `gpt_sda.bin` .. `gpt_sdf.bin`
2. 进入 Bootloader 记录变量：
   ```bash
   adb reboot bootloader
   fastboot devices
   fastboot getvar all > fastboot_getvar.txt 2>&1
   ```
   核对 `unlocked: yes`、当前正常 Android 槽位（`current-slot`）和 `max-download-size`（参考值 `768 MiB`）。
3. **验证应急回退**：使用你自己备份的当前槽位 `boot_<slot>.img` 做一次纯内存引导，确认能回到 Android：
   ```bash
   fastboot -s <设备序列号> boot boot_<slot>.img
   ```

### 2. 自备原厂固件（不可分发）
按 `external/unixnu-iceland/proprietary-files.txt` 从你自己的 `OPD2513` 原厂分区提取，放在工作区 `inputs/`（已被 `.gitignore` 忽略）：

| 分类 | 目录 / 文件 |
| --- | --- |
| Adreno 840 GPU（`ICELAND_GPU_FW_DIR`） | `inputs/gpu-fw/gen80200_aqe.fw`、`gen80200_gmu.bin`、`gen80200_sqe.fw`、`gen80200_zap.mbn` |
| Novatek NT36536 触控 | `inputs/touch-fw/FW_NT36536_HUAXING.img` |
| Qualcomm WCN7860 Wi-Fi | `amss20.bin`、`m3.bin`、`aux_ucode.bin`、`bdwlan.elf`、`regdb.bin`、`qdss_trace_config.cfg` |
| Qualcomm WCN786x 蓝牙 | `brhbtfw20.tlv`、`brhbtnv20.bin` |
| SM8850P ADSP 音频 | `adsp.mdt`、`adsp_dtbs.elf`、`adspr.jsn`、`adsps.jsn`、`adspua.jsn` |

可用附带脚本从你已解包的原厂分区目录一键收集并生成 SHA-256 清单（拒绝写入仓库内部）：

```bash
python3 /path/to/YouNiXNU-iceland-public/tools/extract_opd2513_fw.py \
  --source-dir /path/to/vendor_dump \
  --source-dir /path/to/firmware_mnt_dump \
  --source-dir /path/to/bt_firmware_dump \
  --out ~/younixnu-ws/inputs
# 仅校验已有目录：加上 --check-only
```

### 3. 划分独立 `unixnu` 双系统分区（高危）
> **务必先备份 Android 个人数据！绝对不要照抄他人的 LBA。**
1. 使用上游 `UniXNU/scripts/dual_sys/` 下的 `f2fs-shrink.c` 与 `gpt.py`，缩容 Android F2FS `userdata`（建议保留 ≥140–160 GiB 给 Android）。
2. 在释放出的末尾空间新建独立不重叠的 **`unixnu` 分区**（建议 ≥128–300 GiB）。
3. 重启回 Android 验证原系统与数据正常，然后把你**本机** `unixnu` 分区的精确 LBA 写入 `external/unixnu-iceland/board.toml`：
   ```toml
   [userdata]
   first_lba = <你的 unixnu 分区起始 LBA>
   last_lba = <你的 unixnu 分区结束 LBA>
   lba_bytes = 4096
   ```
4. 用只读校验脚本核对本机 `sgdisk` 与 `board.toml` 完全一致且无分区重叠：
   ```bash
   python3 /path/to/YouNiXNU-iceland-public/tools/check_partition_lba.py \
     --sgdisk-file ./sgdisk_sda.txt \
     --board-toml ~/younixnu-ws/external/unixnu-iceland/board.toml
   ```

### 4. 拉取 IPSW、生成 `data.dbr` 并构建首次镜像（基于上游 `UniXNU` + `uefi-iceland`）
本仓不包含苹果系统镜像与 UEFI 首次建包工具，首次部署需结合上游 `UniXNU`、`uefi-iceland` 与合法获取的 `macOS 27.3 (26C5035r)` IPSW：
1. 生成属于你自己的 `data.dbr`（有 Mac 可用上游 `scripts/make-macos-data-seed.py`；没有真 Mac 可把本仓 `templates/generate-data-seed.yml` 复制到**你自己私有仓库**的 `.github/workflows/generate-data-seed.yml` 手动触发 `workflow_dispatch` 生成并下载，约 `22 MiB`），放入 `inputs/data.dbr`，并将其 APFS Data Volume UUID 写入 `configs/iceland_macos_defconfig` 的 `CONFIG_XNU_OWNER_DATA_VOLUME_UUID`。
2. 参考上游工作流构建首次系统卷与基础 L5 `boot.img`：
   ```bash
   cd ../UniXNU
   ./unixnu defconfig iceland_macos_defconfig -D ../UniXNU-iceland
   ./unixnu fetch
   ./unixnu status --json
   ./unixnu tree
   ./unixnu build all -D ../UniXNU-iceland --out ~/unixnu-out --uefi ../uefi-iceland
   ./unixnu build runtime -D ../UniXNU-iceland --out ~/unixnu-out --uefi ../uefi-iceland
   ./unixnu build userdata --dry-run -D ../UniXNU-iceland --out ~/unixnu-out --uefi ../uefi-iceland
   ./unixnu build userdata -D ../UniXNU-iceland --out ~/unixnu-out --uefi ../uefi-iceland
   ./unixnu bootimg -D ../UniXNU-iceland --out ~/unixnu-out --uefi ../uefi-iceland
   ```
3. 核对 `userdata-root.json` 与 `unixnu` 分区大小后刷入系统卷（**把默认的 `userdata` 改成 `unixnu`！**）：
   ```bash
   fastboot -s <设备序列号> getvar partition-size:unixnu
   fastboot -s <设备序列号> flash unixnu ~/unixnu-out/iceland/macos-27.3-26C5035r/iceland_macos/userdata/userdata-root.img
   ```
   *(USB 3.x 约需 1–2 分钟，USB 2.0 约需 7–10 分钟。)*
4. 使用生成的首次基础 `boot.img` 进行 RAM 临时引导（**不要 `flash boot_a/b`**）：
   ```bash
   fastboot -s <设备序列号> boot <首次基础 boot.img>
   ```

---

## 六、搭建 YouNiXNU 新架构工作区并导入本仓库

### 1. 一键初始化基础工作区并合入本仓源码

```bash
# 默认按 YouNiXNU/manifest 固定提交 direct git clone（不强依赖 repo 工具），加 --dry-run 可先预览
bash /path/to/YouNiXNU-iceland-public/tools/setup_workspace.sh \
  --ws ~/younixnu-ws --with-extras --with-uefi
# 若更习惯使用 repo 工具，加上 --use-repo
```

### 2. 手动合入说明（如未使用 `setup_workspace.sh`）
按照 YouNiXNU 官方文档初始化基础工作区（例如 `~/younixnu-ws`），确保已有上游 `external/unixnu`（含 `build-xnu-4k-baseline.sh`、`corecrypto` 等依赖脚本）、`kernel/common` 与 `.repo/` 清单。

如需通过 `local_manifests/iceland-kernel.xml` 同步内核参考源，其中包含：
- `hardware/qcom/sm8850`（SM8850 公共平台仓库）
- `apple-oss-distributions` 的 `xnu`（`xnu-12377.121.6`）、`AvailabilityVersions`、`libplatform`、`libdispatch`、`libpthread`、`IOStorageFamily`、`IOHIDFamily`
- `corecrypto-2023`

### 2.1 手动合入本仓库源码（⚠️ 注意保留 `Ath12kWifi` 符号链接）

> [!IMPORTANT]
> **防踩坑（263 个 `Ath12kWifi` 相对头文件符号链接）**
> 本仓库为严格纯文本仓库，**不含任何符号链接**。上游 `external/unixnu-sheng/drivers/Ath12kWifi/out/` 原先包含 **263 个相对头文件符号链接**（`ath12k-src`: 80、`mac80211`: 81、`pinned`: 45、`cfg80211`: 31、`crypto`: 12、`wpa-src`: 8、`mhi-src`: 4、`os-src`: 1、`common.h`: 1）。
> **切勿**用本仓的 `external/unixnu-sheng` 直接清空覆盖上游已有目录！应保留上游那份带软链的 `Ath12kWifi/out/` 目录，合入后再校验：
> ```bash
> find ~/younixnu-ws/external/unixnu-sheng/drivers/Ath12kWifi/out -type l | wc -l
> # 正常应输出：263
> ```

```bash
REPO=/path/to/YouNiXNU-iceland-public
WS=~/younixnu-ws

cp -a "$REPO/device/oneplus/iceland" "$WS/device/oneplus/"
cp -a "$REPO/hardware/qcom/sm8850" "$WS/hardware/qcom/"
cp -a "$REPO/external/kits/IcelandDriverBuild" "$WS/external/kits/"
cp -a "$REPO/external/drivers/"* "$WS/external/drivers/"
cp -a "$REPO/external/unixnu/components.toml" "$WS/external/unixnu/components.toml"
cp -a "$REPO/external/unixnu-iceland" "$WS/external/"

# 仅在目标没有现成上游 unixnu-sheng（或确认不覆盖 Ath12kWifi/out 软链）时合并
cp -an "$REPO/external/unixnu-sheng/"* "$WS/external/unixnu-sheng/"
```

### 3. 一键体检工作区与上游仓库列表

```bash
python3 /path/to/YouNiXNU-iceland-public/tools/check_env.py \
  --ws ~/younixnu-ws --show-upstreams
```

已验证上游仓库地址也可随时通过 `--show-upstreams` 查看（包含 `YouNiXNU/docs`、`YouNiXNU/manifest`、`YouNiXNU/kernel_common`、`UniXNU/UniXNU`、`UniXNU/NativeMetal`、`Project-Silicium/Mu-Silicium`、`zhangxucheng018/UniXNU-sm8850-common`、`apple-oss-distributions/xnu`）。

### 4. 确认 14 个独立组件路径
- `external/kits/IcelandDriverBuild`
- `external/drivers/{IcelandStorage,Adreno840,IcelandDisplay,IcelandTouch,IcelandUsb,IcelandAudio,IcelandWifi,IcelandBluetooth,IcelandPogo,IcelandPower,IcelandAcm,IcelandIris,IcelandCamera}`

---

## 七、导出环境变量并编译新架构内核（L1–L4）

```bash
cd ~/younixnu-ws

export UNIXNU_TOOLCHAIN=/opt/unixnu-linux
export CLT_PREFIX="$UNIXNU_TOOLCHAIN/CommandLineTools/usr"
export XCTOOLCHAIN_PREFIX="$UNIXNU_TOOLCHAIN/XcodeDefault.xctoolchain/usr"
export PATH="$CLT_PREFIX/bin:$XCTOOLCHAIN_PREFIX/bin:$UNIXNU_TOOLCHAIN/bin:$PATH"
export IIG="$XCTOOLCHAIN_PREFIX/bin/iig"

export DARWIN_TRIPLE=arm64e-apple-ios27.0
export UNIXNU_SDK_VERSION=27.0
export CROSS_CLANG="$UNIXNU_TOOLCHAIN/llvm/bin/clang"
export CROSS_EXTRA_FLAGS="-fptrauth-function-pointer-type-discrimination -mllvm -disable-atexit-based-global-dtor-lowering"
export CCC_OVERRIDE_OPTIONS="# +-Wno-missing-designated-field-initializers +-Wno-unused-but-set-global"
export ICELAND_MACOS_SDK=/path/to/MacOSX26.1.sdk

# 确保从源码编译全部 125 个 Ath12kWifi 对象
unset ICELAND_ATH12K_OBJS_DIR

# 选中产品并编译内核
lunch uni_iceland-macos27
m -j16 kernel
```

### 预期产出
- 产出内核：`out/uni_iceland-macos27/global__reference/kernel/obj/kernel.macho`（约 143 MB）
- `prelink` 检查应为：`0 conflicts, 0 unresolved, 0 stubbed`
- `IcelandWifi` 从源码编译 `125` 个 `ath12k` 对象 + `2` 个包装对象 = `127` 个对象，产出 `libIcelandWifi.a`。

---

## 八、编译 `NativeAdrenoMetal.bundle` 与更新 `trustcache`（含 QQ 与 Chrome WebGL 修复）

本仓库已包含 `external/drivers/NativeMetal` 修复源码与 `iceland-local-fixes.patch`：
1. **QQ / ANGLE 修复**：`CST_CODE_INLINEASM*` 与 `UBWC_4` / `UBWC_4_MIP` `newTextureView` 视图尺寸校验。
2. **Chrome 159 WebGL 修复**：`NativeAdrenoMetalV2.mm` 默认将 `sDisableUbwcMip` 设为 `YES`，避免 `GraphiteDawnMetal` 在 `TextureMTL.mm:837` 报 `Failed to create MTLTexture view` 连续崩溃 3 次后禁用 GL/WebGL。可通过环境变量 `NATIVE_METAL_ENABLE_UBWC_MIP=1` 或 `NATIVE_METAL_DISABLE_UBWC_MIP=0` 显式覆盖。

可直接调用本仓附带的纯文本参数化脚本完成交叉编译、4 KiB 页签名、`NGPUADD2` 打包与 `trustcache` 更新（零二进制）：

```bash
# 1) 编译并签名 NativeAdrenoMetal.bundle（加 --runtime-dir 可同步生成 NGPUADD2 与 owner-trust）
python3 /path/to/YouNiXNU-iceland-public/tools/build_nativemetal_bundle.py \
  --nm-root /path/to/NativeMetal \
  --unixnu-root /path/to/UniXNU \
  --mesa-src /path/to/mesa-work \
  --mesa-build /path/to/mesa-ir3-build \
  --sdk /path/to/MacOSX26.1.sdk \
  --toolchain /opt/unixnu-linux \
  --out ~/unixnu-out/nativemetal-macos27

# 2) 查看或替换 L5 boot.img 内 trustcache v2 模块的 CDHash
python3 /path/to/YouNiXNU-iceland-public/tools/update_bootimg_trustcache.py \
  --base-bootimg /path/to/base_l5_boot.img --list

python3 /path/to/YouNiXNU-iceland-public/tools/update_bootimg_trustcache.py \
  --base-bootimg /path/to/base_l5_boot.img \
  --replace <旧40位CDHash>:<新40位CDHash> \
  --out /path/to/out_iceland_boot.img
```

脚本内部完整链路说明：
1. **交叉编译与链接**：
   - 使用 Rust（`cargo`，target `aarch64-apple-darwin` release）编译 `native-metal-v2-ffi`（通过 `llvm-objcopy` 重命名 PAC 回调符号 + `RustPacBoundary.c` + `rust-pac-rewrite.py` 重写 PAC）；
   - 编译 C++ `pm4-a740`（`ib_writer`、`emitter`、`sysmem_3d`、`gmem_a740`、`ubwc_a740`、`descriptors_a740`）；
   - 编译 C++ `air-to-nir`（`-DNM_AIR_HAS_MESA=1`）并链接 11 个 arm64e Mesa 静态库（`libfreedreno_ir3.a`、`libir3encode.a`、`libir3decode.a`、`libfreedreno_common.a`、`libnir.a`、`libisaspec.a`、`libcompiler.a`、`libmesa_util.a`、`libmesa_util_c11.a`、`libmesa_util_simd.a`、`libblake3.a`）；
   - 编译 ObjC++ `NativeAdrenoMetalV2.mm` 并使用 `$CLT_PREFIX/bin/ld` 链接产出 `NativeAdrenoMetal.bundle`。
2. **4 KiB 页签名**：对 `NativeAdrenoMetal.bundle` 生成 4 KiB 页 SHA-256 ad-hoc Mach-O `CodeDirectory` 与 `CodeResources`，记录新的 **`CDHash`**。
3. **打包插件与更新 `trustcache`**：
   - 将签名后的 `NativeAdrenoMetal.bundle` 放入 runtime addon（`boot-shims-nativemetal.bin`，格式 `NGPUADD2`）；
   - 将新的 `CDHash` 追加/替换进 `boot.img` 内压缩负载的 `trustcache` 模块（v2 条目格式：`02 00 00 00` + 16B UUID + count + 20B `CDHash`）。**若未同步更新 `trustcache`，新签名的 `.bundle` 会被拒绝加载。**

---

## 九、打包 L5 `boot.img` 并安全引导

### 1. 替换内核打包（不覆盖基础镜像）

```bash
python3 /path/to/YouNiXNU-iceland-public/tools/repack_l5_bootimg.py \
  --base-bootimg /path/to/base_l5_boot.img \
  --kernel ~/younixnu-ws/out/uni_iceland-macos27/global__reference/kernel/obj/kernel.macho \
  --out /path/to/out_iceland_boot.img
```

如需同时替换 ADT，增加 `--adt /path/to/kernel.macho.adt`。脚本会自动校验 `ANDROID!` 头、`ramdisk_size=0`、`header_size=1584` 和 FDT 尾部魔数，并拒绝原地覆盖 `--base-bootimg`。

### 2. RAM 临时引导（PowerShell / Shell）

```powershell
adb -s <设备序列号> reboot bootloader
fastboot devices
fastboot -s <设备序列号> boot E:\path\to\out_iceland_boot.img
```

> 再次提醒：**不要**使用 `fastboot flash boot_a/boot_b`！

---

## 十、进系统后的快速验证清单

通过 SSH 登录平板后，**避免**运行会触发 Xcode CLT 安装弹窗的命令（如 `strings`、`python3`、`clang`、`git`、`nm`、`otool`、`screencapture`）：

1. **启动参数**：`sysctl kern.bootargs` 中不含 `vmm-hide=appleid`。
2. **显示与 GPU**：桌面渲染正常；打开 QQ 无闪屏或按钮缺失；打开 Chrome 访问 `chrome://gpu`，确认 WebGL2 可用且无 GPU 崩溃计数。
3. **Safari**：打开网页与视频播放，确认无 `WebKit.GPU` 卡死。
4. **外设**：验证 Wi-Fi、蓝牙、触控、Pogo 键盘（如有）、扬声器音频、USB、电量与基本睡眠唤醒。
5. **安全重启/回退**：使用系统菜单或 `osascript` 优雅重启，即可自动回到原厂 Android 槽位；切勿直接 `sudo reboot`。

---

## 十一、常见问题排查

| 现象 | 原因与解决方法 |
| --- | --- |
| `kernel-bootstrap`: `/bin/sh: 1: def: not found` | 缺少 `$XCTOOLCHAIN_PREFIX/bin`（`iig`）或未设置 `export IIG="$XCTOOLCHAIN_PREFIX/bin/iig"`。 |
| `ArmDTPlatform`: `overriding '-mios-version-min=27.0' with '--target=arm64e-apple-ios26.3.0'` | 旧缓存 `ios-obj/*.o.json` 残留了 `26.3` 三元组。删除 `legacy-tree/build/xnu/ios-obj` 后重编，确保 `DARWIN_TRIPLE=arm64e-apple-ios27.0`。 |
| `IcelandWifi` 报错找不到 `linux/kconfig.h` | `external/unixnu-sheng/drivers/Ath12kWifi/out/` 缺少 263 个相对头文件符号链接。请从上游 `unixnu-sheng` 保留或恢复，切勿用纯文本拷贝覆盖。 |
| `clang` 不识别 `-fptrauth-function-pointer-type-discrimination` | 误用了系统 `/usr/bin/clang`。确保 `CROSS_CLANG="$UNIXNU_TOOLCHAIN/llvm/bin/clang"` 且工具链 `bin` 在 `PATH` 最前。 |
| Chrome 无法启用 WebGL（显示 `--use-gl=disabled`） | 确认 `NativeAdrenoMetal.bundle` 已包含 `NativeAdrenoMetalV2.mm` 中默认关闭 `NM_LAYOUT_UBWC_4_MIP` 的修改，且新 `CDHash` 已写入 `trustcache`。 |
| `repack_l5_bootimg.py` 报 `Unexpected bootimg v4 header` | `--base-bootimg` 不是 `OPD2513/iceland` 标准的无 ramdisk L5 RAM-boot 镜像（`header_size=1584`, `ramdisk_size=0`）。 |
| 电脑识别到高通 **`900E`**（而非 `9008`） | 崩溃转储模式（通常由高负载超温或异常崩溃触发），不是硬砖。长按电源键 15–30 秒（或电源 + 音量加/减 15–20 秒）强制复位回 Android。 |
| 无法挂载根卷 / 找不到 `Data` 卷 | 检查 `board.toml` 中 `unixnu` 分区的真实 `first_lba`/`last_lba`，以及 `CONFIG_XNU_OWNER_DATA_VOLUME_UUID` 是否与 `inputs/data.dbr` 匹配。 |

---

## 十二、当前新架构边界（如实说明）

为方便开发者准确评估现状，以下部分仍处于过渡阶段：
- **XNU 内核编译**：仍通过 `legacy_adapter` 调用上游 `build-xnu-4k-baseline.sh`、`corecrypto`、`libpthread`、`software-aes-bindings`。
- **L5 引导镜像打包**：仍通过独立的 `tools/repack_l5_bootimg.py` 脚本完成。
- **组件源地址**：14 个组件当前在 `components.toml` 中以 `local://external/...` 注册。
- **闭源固件与图形 Bundle**：闭源固件需用户自备（可用 `tools/extract_opd2513_fw.py` 收集校验）；`NativeAdrenoMetal.bundle` 与 `trustcache` 更新已提供纯文本脚本（`tools/build_nativemetal_bundle.py` + `tools/update_bootimg_trustcache.py`），但 Mesa IR3 静态库、Rust 工具链与 `MacOSX26.1.sdk` 仍需用户自备。
- **苹果在线服务**：本仓库已彻底移除全部 Apple ID / iCloud / Apple Music 在线联网 / FairPlay / IDS / AirDrop 组件，仅面向本地离线系统与驱动开发。
