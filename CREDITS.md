# Credits & Acknowledgments / 致谢与来源声明

<!-- SPDX-License-Identifier: BSD-2-Clause-Patent -->

本项目基于多个开源组织与社区贡献者的工作构建与演进。下表逐项列出各项目/作者在本仓库中**直接引用、移植或借鉴**的内容与对应许可（均以公开源码与 PR 记录为准，不分发任何闭源固件或 Apple 二进制）。

## 上游架构与核心依赖

| 项目 / 作者 | 许可 | 提供 / 借鉴的内容 |
| --- | --- | --- |
| **[YouNiXNU](https://github.com/YouNiXNU)**（[`docs`](https://github.com/YouNiXNU/docs)、[`manifest`](https://github.com/YouNiXNU/manifest)、[`build`](https://github.com/YouNiXNU/build)、[`kernel_common`](https://github.com/YouNiXNU/kernel_common)、[`device_xiaomi_sheng`](https://github.com/YouNiXNU/device_xiaomi_sheng)） | `BSD-2-Clause-Patent`（`build`：`GPL-3.0-only`；`kernel_common`：`APSL-2.0`） | YouNiXNU 新架构规范、分层工作区清单（`default.xml`）、构建与来源校验系统（`envsetup.sh` / `lunch` / `m`）、L1–L4 等价验证体系、发布策略（`release-policy.toml`）、公共内核 UCK 架构及 `sheng` 参考设备树 |
| **[UniXNU](https://github.com/UniXNU/UniXNU)** | `BSD-2-Clause-Patent` | 既有工具链、组件目录规范、macOS 27 / XNU 12377 基础补丁、离线启动脚本、文档规范（`CONTRIBUTING.md`）与双语站点架构 |
| **[UniXNU/UniXNU-iceland](https://github.com/UniXNU/UniXNU-iceland)** | `BSD-2-Clause-Patent` | 一加平板 3 Pro（`OPD2513` / `iceland`）旧版 Format 2 设备树、板级驱动基础、DTS 与历史 XNU 补丁 |
| **[UniXNU/UniXNU-sheng](https://github.com/UniXNU/UniXNU-sheng)** | `BSD-2-Clause-Patent` | `SM8550` 硬件参考驱动、`vendor/sheng` 共用实现及 `Ath12kWifi` 源码（`build_ath12k.py` 由此从源码编译全部 125 个目标文件） |
| **[UniXNU/NativeMetal](https://github.com/UniXNU/NativeMetal)** | `MIT` | `NativeAdrenoMetal` 金属图形翻译层与着色器编译基础 |
| **[apple-oss-distributions/xnu](https://github.com/apple-oss-distributions/xnu)** | `APSL-2.0` | XNU 12377.121.6 内核源码与补丁上下文 |
| **[Mesa](https://gitlab.freedesktop.org/mesa/mesa)**（freedreno / ir3） | `MIT` | `ir3` / `NIR` 着色器编译栈与 Adreno 硬件参考 |
| **[Project-Silicium/Mu-Silicium](https://github.com/Project-Silicium/Mu-Silicium)** | 按上游许可 | ARM64 UEFI 平台集成参考 |

## 调度、性能与 PR 专项致谢

| 作者 / 项目 | 许可 | 提供 / 借鉴的内容 |
| --- | --- | --- |
| **[mzakamin-hub/UniXNU-iceland](https://github.com/mzakamin-hub/UniXNU-iceland)** | `BSD-2-Clause-Patent`（子项保留原许可，详见其 `NOTICE.md`） | 借鉴 `8f9ca28`（OnePlus Pad 4 / OPD2514）同系平板调度思路：解锁真实 `dom1` Prime `4.608 GHz` OPP、预测性/平滑温控策略、`Mode 3` 阶梯温墙与 4 档 `perf_mode` 门禁 |
| **[wanwei1028/UniXNU-infiniti](https://github.com/wanwei1028/UniXNU-infiniti)** | `BSD-2-Clause-Patent`（`QcomIris`：`GPL-2.0-only`；详见其 `NOTICE.md`） | 借鉴 `PLK110` 调度策略与算法设计：独立 CPU `MC4` / `SH5` / `ACV` BCM 投票隔离带宽思路、负载爬坡与回读/温控保护思路 |
| **[ye3912](https://github.com/ye3912)** — [UniXNU/NativeMetal#154](https://github.com/UniXNU/NativeMetal/pull/154) | `MIT` | 通用 Mesa `85fda` `ir3` 优化补丁与异步无 fsync 磁盘缓存思路（`perf(ir3,cache)`） |
| **[InSnh-Gd](https://github.com/InSnh-Gd)** — [UniXNU/NativeMetal#163](https://github.com/UniXNU/NativeMetal/pull/163) | `MIT` | `air-to-nir` 结构体对齐传播、4 字节对齐 `memset` 向量化与 `fast_pow` / `atan2` 数学化简（`perf(air-to-nir)`） |
| **[Jelly10086](https://github.com/Jelly10086)** — [UniXNU/UniXNU#482](https://github.com/UniXNU/UniXNU/pull/482) | `BSD-2-Clause-Patent` | 为 `NativeMetal` air-cache 预编译增加可选 `--fc-manifest` 参数支持 |

## 延伸硬件与历史参考

部分底层驱动与寄存器偏移/初始化顺序参考了上游 `mzakamin-hub/UniXNU-iceland/NOTICE.md` 中已列出的公开资料（仅参考硬件事实，未混入闭源二进制）：

- [UniXNU-xiaomipad8pro](https://github.com/lenzhang/UniXNU-xiaomipad8pro)（`lenzhang`）、[UniXNU-caihong](https://github.com/breezeczz/UniXNU-caihong)（`breezeczz`）、[unixnu-elden](https://github.com/Thxsry/unixnu-elden)（`Thxsry`）
- [onepluspad-2pro-macos](https://github.com/yzddmr6/onepluspad-2pro-macos)（`yzddmr6`）
- [hakios-arm64e-dada](https://github.com/superboyyy/hakios-arm64e-dada)（`superboyyy`）
- Linux 主线 / Qualcomm 下游 / [tb323fu-linux](https://github.com/joonhoekim/tb323fu-linux)（`GPL-2.0`，仅作寄存器与时序事实参考）

> 若有遗漏或署名表述需调整，欢迎提交 Issue / PR 提醒补充或修正。
