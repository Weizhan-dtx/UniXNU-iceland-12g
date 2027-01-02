# YouNiXNU 社区与贡献规则（整理自官方仓库）

<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->

本文件汇总自以下官方文档与策略文件（未编造任何额外条款，如有更新请以官方仓库为准）：

- [YouNiXNU/docs（README / kernel / verification）](https://github.com/YouNiXNU/docs/blob/main/zh/README.md)
- [YouNiXNU/manifest — release-policy.toml](https://github.com/YouNiXNU/manifest/blob/main/release-policy.toml)
- [UniXNU/UniXNU — CONTRIBUTING.md](https://github.com/UniXNU/UniXNU/blob/main/CONTRIBUTING.md)

> YouNiXNU 是隶属于 UniXNU 的实验性组织，用于架构重构、技术验证与改进测试，后续将合回 UniXNU 主线。

---

## 1. 仓库职责分层

| 层级 / 仓库 | 负责内容 |
| --- | --- |
| `manifest` | 公共项目、OS Profile（如 `macos27`）、系统补丁清单与 `release-policy.toml` |
| `build` | 配置解析、构建命令与校验工具（`GPL-3.0-only`） |
| `kernel_common`（UCK） | XNU 源码与可跨设备复用的公共修改（`APSL-2.0`） |
| `device_<vendor>_<codename>` | 板级 DTS、外设选择、组件引用、分区与板级专用补丁（`BSD-2-Clause-Patent`） |
| 独立组件仓库 | 可复用的驱动、库、加载器与构建工具 |
| `docs` | 中英文架构、设备树、内核、迁移与验证文档（`BSD-2-Clause-Patent`） |

- **板级策略放设备仓，共享 SoC 操作放 SoC 仓，可复用驱动/库放组件仓**。
- 仅在某块板子上实测过的阈值（如特定调度参数）应留在对应设备仓；抽象出通用机制后，鼓励通过 PR 合入 UCK 或对应组件仓。

## 2. 补丁归属与 `series.toml` 规范

1. 按顺序维护 `patches/xnu-12377/series.toml`，每条 `[[patch]]` **必须**填写：`file`、`reason`、`owner`、`review_when`（可选 `root`）；导入旧补丁时建议附带原始字节 `sha256` 与 `origin`。
2. 遵循“每个提交只处理一项逻辑改动”，保留原作者、版权声明与 `SPDX-License-Identifier`（以及 XNU 上游 `APPLE_LICENSE`）。
3. 提交公共修改到 UCK 时，需说明故障现象、共用依据、可移除的下游私有补丁、已测试与未测试的目标，行为变化需附改动前后对比证据。
4. 合并公共补丁后，删除重复的下游条目，并在验证通过前保留上一组版本用于回退。

## 3. L1–L4 验证与发布策略

| 层级 | 检查内容 |
| --- | --- |
| L1 | 解析后配置与有效补丁哈希 |
| L2 | XNU 源码树摘要、补丁顺序、文件权限与符号链接 |
| L3 | DTB 与规范化 ADT 哈希及节点属性 |
| L4 | 预链接 `kernel.macho` 与符号布局 |

- 日常开发可使用 `--allow-dev` 生成非正式报告。
- **正式验收要求**（见 `YouNiXNU/build` 的 `git_info.py` / `provenance.py`）：所有声明仓库均已检出、**工作树干净**、固定为**40 位小写提交 SHA**，并同步设备清单中声明的所有可选分组。
- **`release-policy.toml` 默认拒绝策略**：`allowed_targets = []`、`require_clean_worktree = true`、`require_manifest_pins = true`、`require_no_policy_override = true` —— 未经授权的目标不得以官方正式版名义发布。
- 仅凭 CI 构建通过不能证明满足正式验收条件。

## 4. 严格零二进制规范（必守）

**严禁**向任何源码仓库提交：

- Apple IPSW、DMG、AEA、kernelcache、trustcache、Data seed 或其他苹果闭源产物；
- 高通/厂商闭源固件（`.bin`、`.fw`、`.mbn`、`.tlv`、`.img` 等）、Mach-O / ELF 二进制或预编译 `.a` / `.o` / `.dylib` / `.kext` / `.bundle`；
- 个人设备序列号、局域网 IP、账号、令牌、密钥与任何私人信息。

本公开仓同时遵守离线纯净原则，**暂不提供任何 Apple 在线服务**（Apple ID / iCloud / Apple Music 等）。

## 5. 文档、署名与许可规范

- 涉及 `UniXNU` / `YouNiXNU` 共享文档变更时，需按 `UniXNU` 规范同步更新中英文页面。
- 必须保留原版权声明、来源提交哈希与 `SPDX-License-Identifier`；引用或移植他人代码/算法时在 `CREDITS.md` 与对应文件注释中写明来源与许可（详见 [LICENSE](LICENSE) 与 [CREDITS.md](CREDITS.md)）。
- 提交信息前缀按 `feat(<area>)`、`fix(<area>)`、`docs`、`build(<area>)`、`chore` 保持清晰单一主题。
- 若涉及 GPL 资料（如 Linux 内核/高通下游），仅参考硬件事实（寄存器偏移/值/顺序）并在注释中注明，不混入未授权代码；各自组件保留原许可（`Ath12kWifi`、`QcomIris` 为 `GPL-2.0-only`）。

## 6. 本机实机测试与安全红线

- 宿主检查结果与真机测试结果**必须分开如实记录**，未上机验证的改动必须明确标注“待验证”。
- 测试与日常引导 macOS **仅使用 `fastboot -s <序列号> boot <boot.img>`** 做 RAM 临时引导。
- **严禁**盲目 `fastboot flash boot_a/boot_b/init_boot/vendor_boot/dtbo/vbmeta`、`fastboot flash userdata`、乱切 A/B 槽位、照抄他人 GPT LBA、或让 AI 无人值守执行高危操作。
