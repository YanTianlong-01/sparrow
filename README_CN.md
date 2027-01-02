<p align="center">
  <img src="docs/assets/sparrow-icon.png" alt="Sparrow" width="112" />
</p>

<h1 align="center">Sparrow</h1>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue.svg" alt="License" /></a>
  <a href="https://github.com/paperniuk/splash/releases/tag/1.9.3-m1"><img src="https://img.shields.io/badge/upstream-Splash%201.9.3--m1-1aa874.svg" alt="Upstream Splash 1.9.3-m1" /></a>
  <a href="#21-运行要求"><img src="https://img.shields.io/badge/platform-Apple%20Silicon%20M1--M6%20(16GB%20Mac)-black.svg" alt="Platform" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <strong>简体中文</strong>
</p>

**Sparrow** 是一款专门针对 **16GB 统一内存 Apple Silicon Mac** 深度优化的本地推理引擎与 Web 控制台，面向 **`Qwen4-35B-A3B`** 模型的长上下文日常本地推理——**无需清空后台软件，也能流畅高速运行**。

> **上游致谢与说明**
> - **底层推理引擎**：源自 **[incoai/splash](https://github.com/incoai/splash)** 与 **[paperniuk/splash](https://github.com/paperniuk/splash)**（均为 Apache 2.0 协议），当前已同步至 **`paperniuk/splash 1.9.3-m1`**（包含官方 `Splash 1.9.3` 全部特性，并集成 Apple7/8 原生 Metal 算子以提供 **M1/M2 实验性支持**）；后续上游同步将持续对齐 `paperniuk/splash` 的 `1.9.x-m1` 版本。
> - **前端 Web UI**：零外部依赖的轻量控制与聊天面板（`panel/`，默认英文，支持右上角一键切换简体中文），界面布局参考 **Strata** 设计风格。

## 目录

1. [为什么做 Sparrow](#1-为什么做-sparrow)
2. [安装](#2-安装)
3. [性能实测](#3-性能实测)
4. [智商与质量验收](#4-智商与质量验收)
5. [核心优化机制](#5-核心优化机制)
6. [环境变量与 KV 格式](#6-环境变量与-kv-格式)
7. [推荐模型](#7-推荐模型)
8. [上游同步机制](#8-上游同步机制)
9. [开源协议与致谢](#9-开源协议与致谢)

---

## 1. 为什么做 Sparrow

> **只用约 6 GB 内存，在 16GB Mac 上跑出日常可用的高速 35B 推理。**

大多数在 16GB Mac 上运行 30B+ 本地大模型的方案，都默认你把电脑“清空”——必须先关掉 Chrome、IDE、微信等所有常用软件，否则立刻 OOM 或严重卡顿。

**Sparrow 完全不需要把 16GB 内存全部占满。** 在 `--max-memory 7424M` 预算与 **96K–256K 上下文** 配置下，Sparrow 的实测峰值内存占用仅 **5.67–6.79 GB**（即使在 128K 超长上下文下也不到整机 16GB 的 43%）：

- **短/中等上下文（日常问答、代码、数学推理）· 峰值仅 5.80 GB 内存** → Decode 均速高达 **37.2–38.2 tok/s**（专家命中率 **93.4%**）。
- **16K 长上下文（96K 预算）· 峰值仅 6.62 GB 内存** → Decode 均速 **28.2 tok/s**（峰值达 **28.6 tok/s**，同预算下是官方原版 Splash 1.9.2 的 **2.30 倍**，常驻 MoE 专家高达 **33.2%**！）。
- **32K 长上下文（96K 预算）· 峰值仅 6.64 GB 内存** → Decode 均速 **24.4 tok/s**（峰值 **26.8 tok/s**，是官方原版 Splash 1.9.2 的 **2.67 倍**）。
- **256K 超长上下文解锁 · 峰值仅 6.41–6.79 GB 内存** → 16K 达 **27.9 tok/s**，拉到 **128K 超长上下文**依然能跑 **18.45 tok/s**（常驻专家 **3,158** 个，大海捞针 100% 通过）。
- **16K–32K 每次 256-token 回复仅读盘约 6.2–6.6 GB**（专家命中率高达 **93.6%–93.8%**，比原版 Splash 1.9.2 的 38–40 GB/次 **减少 83%–85% SSD 读取**）。
- **~1.0 秒冷重启秒级恢复**：开启持久化缓存（`--persistent-cache`）后，即使关闭引擎或重启电脑，再次回到 16K 会话只需 **1.01 秒** 即可恢复，无需重新预填充近 50 秒。

这在实际日常使用中**非常实用**：平时使用 Mac 时，浏览器标签页、编辑器/IDE、终端、聊天软件等往往已经占用大量内存（甚至系统已经进入 `warning` 内存压力和 swap 状态）。Sparrow 专门为这种真实桌面负载设计——为 macOS 与日常软件留出约 **9–10 GB** 空间的同时，依然能以 **24–38 tok/s** 的可观速度流畅运行 35B MoE 模型与 96K–256K 长上下文。

---

## 2. 安装

> **包含运行要求，以及从桌面端开箱即用到命令行与源码编译的 4 种安装启动方式。**

### 2.1 运行要求

- **硬件**：
  - **Apple Silicon M3 / M4 / M5+（Apple9+）**：完整实测验证、主力推荐（Metal 4 / MPP 算子），专为 **16GB 统一内存** 优化（同样适用于 24GB+ Mac）。
  - **Apple Silicon M1 / M2（Apple7/8）— *Beta / 实验性支持***：基于 `paperniuk/splash` 的 Apple7/8 原生 `simdgroup_matrix` 算子，已整合进同一份通用二进制与 `Sparrow.dmg` 中（一份安装包同时兼容 M1–M6）。由于作者当前主力验证机为 M3，M1/M2 标注为 **Beta / 实验性支持**，欢迎 M1/M2 用户在 Issue 中反馈实测体验与速度数据！
- **系统**：**macOS 26.4 及以上**。
- **Python（仅命令行/源码版需要）**：Python **3.12 / 3.13 / 3.14**；下载桌面版 **`Sparrow.dmg`** 内置独立运行时，**无需安装 Python**。
- **Xcode（仅源码编译需要）**：直接下载 `Sparrow.dmg` 或预编译包**无需安装 Xcode**。

### 2.2 macOS 桌面应用（`Sparrow.dmg`，小白首选、开箱即用）

1. 前往 [GitHub Releases](https://github.com/YanTianlong-01/sparrow/releases) 下载 `Sparrow-v1.0.1-macos-arm64.dmg`（单份通用包同时支持 M1/M2 Beta 与 M3+，内置 App 自动检测与一键更新）。
2. 双击打开 `.dmg`，将 **`Sparrow.app`** 拖入右侧的 **应用程序（Applications）** 文件夹（已内置独立 Python 运行时、Metal 4 引擎、菜单栏实时监控与两步引导页）。
3. 双击 **`Sparrow.app`** 即可启动使用。

> [!IMPORTANT]
> **首次打开若提示：“已损坏，无法打开，你应该将它移到废纸篓。”**
> 这是因为开源社区免费自签名构建没有做苹果付费开发者公证，触发了 macOS 隔离拦截，**并不是文件损坏**。按下面 4 步 5 秒即可解决：
> 1. 先确认已将 **`Sparrow.app`** 拖入「应用程序」文件夹；
> 2. 打开 macOS 自带的 **终端（Terminal）**，输入 **`xattr -cr `**（⚠️ **注意：`-cr` 后面一定要加上一个空格**）；
> 3. 直接把「应用程序」里的 **`Sparrow.app` 图标拖动到终端窗口里面**（终端会自动填入完整路径）；
> 4. 按下 **回车键（Enter）**，之后即可正常双击打开。

### 2.3 下载预编译命令行包（无需 Xcode）

1. 前往 [GitHub Releases](https://github.com/YanTianlong-01/sparrow/releases) 下载 `sparrow-v1.0.1-macos-arm64.tar.gz`。
2. 解压并移除 macOS 隔离标记（社区自签名构建）：
   ```bash
   tar -xzf sparrow-v1.0.1-macos-arm64.tar.gz
   cd sparrow-v1.0.1
   xattr -cr .
   ```
3. 启动 Web 控制与聊天面板：
   ```bash
   ./sparrow panel
   ```
   浏览器会自动打开 `http://127.0.0.1:8787`（右上角可随时切换中文界面）。在 **设置与关于** 中填写模型名称或本地 `.gguf` 路径后，点击右上角 **加载** 即可使用。
   *（预编译包首次加载时，`./sparrow` 会自动创建一次本地 `python/` 虚拟环境并安装所需 Python 依赖，无需 Xcode。）*

### 2.4 从源码编译

```bash
git clone https://github.com/YanTianlong-01/sparrow.git
cd sparrow
make -j4 all
./sparrow panel
```

*（若 `xcrun` 找不到 Xcode 的 Metal 工具链，可执行：`DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer make XCRUN="xcrun --no-cache" -j4 all`；如需自行打包 `Sparrow.app` 与 `Sparrow.dmg`，执行 `python3 desktop/build_app.py`。）*

### 2.5 命令行直接启动 OpenAI / Anthropic 兼容 API

使用 Hugging Face 自动拉取（自动匹配对应的 DFlash2 草稿模型）：

```bash
SPLASH_CACHE_DELTA=0.3 SPLASH_CACHE_PREDICT=1 \
./sparrow serve \
  --model unsloth/Qwen4-35B-A3B-GGUF:UD-IQ2_XS \
  --language-only \
  --max-memory 7424M \
  --max-concurrent-requests 1 \
  --max-context 96K \
  --kv-format int8 \
  --port 8000
```

如需离线加载本地 GGUF 与 DFlash2 草稿模型：

```bash
SPLASH_CACHE_DELTA=0.3 SPLASH_CACHE_PREDICT=1 \
./sparrow serve \
  --model-dir /path/to/Qwen4-35B-A3B-IQ2_XS-00001-of-00002.gguf \
  --model Qwen4-35B-A3B \
  --draft-model /path/to/dflash2-draft \
  --language-only \
  --max-memory 7424M \
  --max-concurrent-requests 1 \
  --max-context 96K \
  --kv-format int8 \
  --port 8000
```

*（在 `Qwen4-35B-A3B` 上可传 `--kv-format nvfp4` 启用原生 4-bit KV 压缩，每 token 仅 `6,400 B` 对比 `int8` 的 `11,040 B`，同等 KV 空间多装约 1.7 倍上下文；传 `--served-model-name <自定义名> --announce-served-name` 可自定义 `/v1/models` 与 API 返回的模型显示名称；传 `--host 0.0.0.0` 可将 API 监听开放至局域网（默认仅 `127.0.0.1`）；传 `--api-key <KEY>` 可启用自定义 API Key 鉴权（默认不设 Key）。以上四项均支持在 Web 控制面板的「设置与关于」中直接配置。）*

> [!TIP]
> **进阶画质/精度技巧：将 n-gram（PLE）分片替换为 `Q8_0`（不增峰值内存、几乎不掉速）**
> `Qwen4-35B-A3B` 的第 2 分片（`*-00002-of-00002.gguf`）单独存放 205 亿参数的 n-gram 嵌入表（`per_layer_token_embd.weight`），Sparrow 原生将其按行从 SSD 流式读取，不塞入统一内存。
> 如果硬盘多出 **~10 GB 空间**，可以**保持主模型（第 1 分片 `AD-IQ2_XS` / `UD-IQ2_XS`）不变**，仅将第 2 分片换成 **`Q8_0`** 版本（`21.76 GB`，相比 `Q4_0`/`IQ4_NL` 的 `11.52 GB` 反量化误差直降 **14 倍**），在不增加峰值内存且不降速的前提下进一步提升推理与数学准确度：
> - **AtomicChat 模型**：下载 [`Qwen4-35B-A3B-Uncensored-Q8_0-00002-of-00002.gguf`](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF)，重命名或软链接为与第 1 分片对应的 `*-00002-of-00002.gguf` 放在同一目录即可。
> - **Unsloth 模型（支持魔搭国内直连）**：从 [Hugging Face `engram/`](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF/tree/main/engram) 或 [ModelScope 魔搭 `engram/`](https://modelscope.cn/models/unsloth/Qwen4-35B-A3B-GGUF/files) 下载 `Qwen4-35B-A3B-engram-Q8_0.gguf_file` 与 `set_split.py`，执行 `python3 set_split.py Qwen4-35B-A3B-engram-Q8_0.gguf_file 2 2` 修正分片头后，替换原第 2 分片文件名即可。
> *（完整 Q8_0 vs Q4_0 对照实测数据见 [benchmarks/ple-ngram-q8-vs-q4/README.md](benchmarks/ple-ngram-q8-vs-q4/README.md)。）*

任意 OpenAI / Anthropic 兼容客户端（DeepSeek Harness、Claude Code、OpenCode、Codex、Cursor 等）均可接入：
- OpenAI Base URL：`http://127.0.0.1:8000/v1`
- Anthropic Base URL：`http://127.0.0.1:8000`
- 一键接入 Agent Harness：在命令行执行 `./sparrow setup dsh`（自动备份并写入 DeepSeek Harness `dsh 0.2+` 的 `~/.dsh/cordis.patch.yml`）、`./sparrow claude`、`./sparrow codex`、`./sparrow opencode`，或直接在 Web 面板「设置与关于 → 连接你的工具 → 一键接入 Agent Harness」中一键配置并测试工具调用。

---

## 3. 性能实测

> **公平实测对比：Sparrow 1.9.2 vs. 官方原版 Splash 1.9.2（同模型、同预算）。**

以下数据均在同一台 **16GB Apple M3 MacBook Air**（macOS 27.0.1，无风扇，后台保持日常应用与 ~10 GB 系统 swap）上连续正面实测，**完全相同的 `Qwen4-35B-A3B`（`AD-IQ2_XS` GGUF）+ DFlash2 草稿模型**，**完全相同的参数**：`--max-memory 7424M --max-concurrent-requests 1 --language-only`（全新随机前缀全冷启动，固定输出 256 token，`temperature=0`，全部通过大海捞针检索；~0.7K 每组 3 轮，16K/32K 每组 2 轮，128K 单轮）。**TTFT**（Time To First Token）为全冷启动首字输出时间；开启 H2 持久化缓存（`--persistent-cache`）复用已有前缀时可降至 **~1–8 秒**。

### 3.1 短上下文（~0.7K tokens，`--max-context 96K`）

| 引擎与配置 | Decode 常驻专家槽位 | 首字输出 TTFT | Prefill 均速 (tok/s) | Decode 均速 (tok/s) | 各轮 Decode (tok/s) | 专家命中率 | 单次 256-tok 读盘 | 引擎峰值内存 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **官方原版 Splash 1.9.2（未改动）** | 1,306 (12.8%) | 3.31 s | 199.0 | **13.66** | 13.42 / 13.33 / 14.27 | 53.12% | 34.06 GB | 5.27 GB |
| **Sparrow 1.9.2（`δ=0` 精确路由）** | **2,644 (25.8%)** | **2.84 s** *（−14%）* | **231.6** *（+16%）* | **19.40** *（+42.0%）* | 18.95 / 19.42 / 19.85 | 77.18% | 18.94 GB *（−44%）* | 5.67–5.68 GB |
| **Sparrow 1.9.2（`δ=0.3` 默认）** | **2,644 (25.8%)** | **2.98 s** *（−10%）* | **220.4** *（+11%）* | **28.44** *（2.08×）* | **26.73 / 29.57 / 29.20** | **90.68%** | **8.68 GB** *（−75%）* | **5.67–5.68 GB** |

### 3.2 16K 长上下文（~15,906 tokens，`--max-context 96K` / `256K`）

| 引擎与配置 | Decode 常驻专家槽位 | 首字输出 TTFT | Prefill 均速 (tok/s) | Decode 均速 (tok/s) | 各轮 Decode (tok/s) | 专家命中率 | 单次 256-tok 读盘 | 引擎峰值内存 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **官方原版 Splash 1.9.2（`96K`，未改动）** | 1,306 (12.8%) | 49.09 s | 324.0 | **12.26** | 12.31 / 12.22 | 51.57% | 38.41 GB | 5.35–5.49 GB |
| **Sparrow 1.9.2（`δ=0`, B2+B3+H1, `96K` 精确）** | **3,397 (33.2%)** | 54.22 s | 293.4 | **14.43** *（首轮 18.52）* | 18.52 / 11.82 | **82.22%** | 16.97 GB *（−56%）* | 6.62–6.63 GB |
| **Sparrow 1.9.2（`δ=0.3`, B2+B3+H1, `96K` 默认）** | **3,397 (33.2%)** | 51.67 s | **307.8** | **28.20** *（2.30×）* | **28.57 / 27.83** | **93.62%** | **6.56 GB** *（−83%）* | **6.62 GB** |
| **Sparrow 1.9.2（`δ=0.3`, B2+B3+H1, `256K` 解锁）** | **3,158 (30.8%)** | 53.55 s | **297.1** | **27.90** *（2.28×）* | **28.78 / 27.07** | **92.40%** | **7.11 GB** *（−81%）* | **6.41–6.42 GB** |

### 3.3 32K 长上下文（~31,907 tokens，`--max-context 96K`）

| 引擎与配置 | Decode 常驻专家槽位 | 首字输出 TTFT | Prefill 均速 (tok/s) | Decode 均速 (tok/s) | 各轮 Decode (tok/s) | 专家命中率 | 单次 256-tok 读盘 | 引擎峰值内存 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **官方原版 Splash 1.9.2（`96K`，未改动）** | 1,306 (12.8%) | 114.20 s | 279.4 | **9.15** | 7.97 / 10.73 | 53.34% | 40.28 GB | 5.53–5.62 GB |
| **Sparrow 1.9.2（`δ=0.3`, B2+B3+H1, `96K` 默认）** | **3,397 (33.2%)** | 125.34 s | 254.6 | **24.40** *（2.67×）* | **26.76 / 22.43** | **93.78%** | **6.15 GB** *（−85%）* | **6.63–6.64 GB** |

### 3.4 128K 超长上下文（`128,468` tokens，`--max-context 256K` 解锁）

| 引擎与配置 | Decode 常驻专家槽位 | 首字输出 TTFT | Prefill 均速 (tok/s) | Decode 均速 (tok/s) | 各轮 Decode (tok/s) | 专家命中率 | 单次 256-tok 读盘 | 引擎峰值内存 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Sparrow 1.9.2（`δ=0.3`, B2+B3+H1, `256K` 解锁）** | **3,158 (30.8%)** | **474.80 s** *（7 分 55 秒）* | **270.6** | **18.45** | **18.45** *（2.7 tok/cycle）* | **92.81%** | **7.11 GB** *（+734 MB KV）* | **6.79 GB** |

> **同模型同预算（`7424M / IQ2_XS`）核心结论**：
> - **常驻专家槽位扩大至 2.60 倍**：同为 `7424M` 预算，Sparrow 将 decode 常驻专家槽从原版 `1,306 (12.8%)` 提升至 **`3,397 (33.2%)`**（整整三分之一的全模型专家！），即使拉到 **128K 超长上下文**，实际峰值内存仍稳压在 **5.67–6.79 GB**（远低于 ~8.3 GB macOS 分页悬崖）。
> - **H1 超薄 KV 100% 逐位无损验收通过**：在 `δ=0`、`temperature=0`、`--verify-rows all` 条件下对跑 8K 与 16K 提示词，开启（`SPLASH_THIN_KV=1`）与关闭（`0`）输出 **100% 逐字符完全一致**（551/551 与 444/444 字符），热 KV 块缓存（仅 `162 MiB`）命中率高达 **95.6%**。
> - **默认缓存优先模式（`δ=0.3`）**：**短上下文提速 2.08×**（`13.66 → 28.44 tok/s`，连续热缓存代码/数学对话实测达 **37.2–38.2 tok/s**，见下节）、**16K 提速 2.30×**（`12.26 → 28.20 tok/s`）、**32K 提速 2.67×**（`9.15 → 24.40 tok/s`），解锁 **256K** 后在 **128K 超长上下文**依然跑出 **`18.45 tok/s` Decode / `270.6 tok/s` Prefill / `6.79 GB` 峰值内存**，同时单次 SSD 读盘量暴降 **83%–85%**（从 38–40 GB 降至仅 **6.15–6.56 GB**，SSD 损耗减少 5.9–6.5 倍）。

- **逐字符精确性验证通过**：在 `SPLASH_CACHE_DELTA=0`、`temperature=0`、`--verify-rows all` 条件下连续两轮测试，开启与关闭 `SPLASH_PREFILL_SWAP` 的输出 **100% 逐字符一致**。
- **长文检索稳定性**：全部 14/14 轮测试通过大海捞针检索验证（`needle_ok=true`，零内存审计异常）。

---

## 4. 智商与质量验收

> **智商质量验收与短上下文速度：`δ=0` vs. `δ=0.3`（100 题公开基准实测）。**

为验证缓存优先路由（`δ=0.3`）是否会影响模型能力，我们在同台 16GB M3 MacBook Air（`Sparrow 1.9.2`，`7424M / 96K / AD-IQ2_XS`，峰值内存同为 `5.80 GB`，`temperature=0`）上连续对跑了 **100 道标准公开基准题**：
- **HumanEval-60**：均匀抽取 60 道 Python 编程题（`reasoning_effort="none"`，独立子进程运行官方单元测试判分）。
- **MATH-500-40**：按难度 Level 1–5 各分层抽取 8 道共 40 题（`reasoning_effort="low"`，`max_tokens=2048`），并对所有自动判错样本逐题人工核验数学等价性。

| 评测集 | 路由配置 | 自动判分 | 人工复核真实得分 | 平均 Decode 速度 | 总耗时 |
|---|---|---:|---:|---:|---:|
| **HumanEval-60**（短上下文代码单测） | `δ=0`（精确） | 51 / 60 (85.0%) | **51 / 60 (85.0%)** | 24.4 tok/s | 525.2 s |
| **HumanEval-60**（短上下文代码单测） | **`δ=0.3`（默认）** | **53 / 60 (88.3%)** | **53 / 60 (88.3%)** | **37.2 tok/s (+52%)** | **340.5 s** |
| **MATH-500-40**（L1–L5，`low` thinking） | `δ=0`（精确） | 37 / 40 (92.5%) | **39 / 40 (97.5%)** | 27.2 tok/s | 810.3 s |
| **MATH-500-40**（L1–L5，`low` thinking） | **`δ=0.3`（默认）** | 35 / 40 (87.5%) | **37 / 40 (92.5%)** | **38.2 tok/s (+40%)** | **615.5 s** |
| **100 题综合总分** | **`δ=0` vs `δ=0.3`** | **88 vs 88 (88.0%)** | **90 vs 90 (90.0%)** | **37–38 tok/s** | **22.3m → 15.9m** |

> **实测结论**：
> - **短/中等上下文速度更快**：没有长上下文 KV 注意力负担时，Sparrow 在 `δ=0.3` 下实测平均解码速度高达 **37.2–38.2 tok/s**（专家命中率 **93.4%**，峰值内存仅 **5.80 GB**）。
> - **`δ=0.3` 对模型能力几乎没有影响**：100 题综合得分完全打平（人工复核 **90/100 vs 90/100**，自动判分 **88/100 vs 88/100**）；代码单测上 `δ=0.3` 甚至略高（`88.3%` vs `85.0%`），仅在极难 L5 长推理数学题上 `δ=0` 保有微小优势（`39/40` vs `37/40`）。
> - **大幅降低 SSD 读盘损耗**：100 题累计 SSD 读取量从 **1,972.5 GB 降至 537.9 GB（−72.7%，少读 1.43 TB）**，SSD 阻塞总时间 `work_ms` 下降 **75%**（`649.3 s → 162.3 s`）。

---

## 5. 核心优化机制

> **针对 16GB 低内存环境，在官方 Splash 之上深度定制的 7 项核心优化机制。**

Sparrow 在 Splash 1.9.2 原生 Metal 4 算子、DFlash2 推测解码与 SSD 流式 MoE 架构之上，加入了以下面向 16GB Mac 的核心优化（完整原理见 [docs/sparrow-optimizations.md](docs/sparrow-optimizations.md)）：

1. **无损超薄 KV NVMe 溢出（`SPLASH_THIN_KV=1`，H1 — `>32K` 上下文默认开启）**
   Qwen4 的 10 层全注意力层本来就只通过 `QSAIndexer` 挑选 Top-512 个 4-token 块（2,048 tokens）。受 HorizonKV 启发，Sparrow 对推测解码多验证行的 `KvBlockCache` 缺失请求去重，将热 KV 块下限从上游 24 行（`487 MiB`）精确压至 16 行最坏上界（**`325 MiB`**，数学上永不溢出），并将常驻 KV 上限缩至 `4K` + `512`-token 滑窗、其余冷 KV 页按需直落 NVMe——为 MoE 专家缓存净腾出约 **~600 MiB** 并直接解锁 **256K 上下文**，同时保持每步精确 `QSAIndexer` 注意力 **100% 逐位无损**。
2. **Prefill↔Decode 1:1 内存复用（`SPLASH_PREFILL_SWAP=1`，阶段 B3）**
   Decode 阶段里约 `463 MiB` 的 prefill 专用暂存区原本处于闲置状态。Sparrow 将极小的 RoPE 表移入 `DecodeArena`，在进入 decode 时释放 prefill 专用缓冲区并 1:1 借给 `ExpertStore` 扩容 decode 专家槽位，与 H1 完美叠加额外增加 **+490 个专家槽**且**零额外峰值内存**（并修复了高压下的 `ReplyDraft` 竞态保护）。
3. **持久化冷会话（`--persistent-cache`，H2 — Web 面板默认开启）**
   将前缀与 KV 状态持久化保存在 SSD 缓存目录中，引擎卸载或电脑重启后再次打开 16K–96K 长文档/代码库会话，首字延迟从近 50 秒骤降至 **~1.0 秒**（提速 48 倍）。
4. **闲置 Spill 预留回收至 100% 常驻下限（阶段 B2）**
   当关闭超薄 KV（`SPLASH_THIN_KV=0`）或 `--max-context ≤ 32K` 时，跳过不会触发的 KV spill 预留，将全部规划槽位锁定到 100% 常驻 floor，避免 16GB 机器在 macOS `warning` 内存压力下无法弹性扩容。
5. **变更感知复制推测草稿（`SPLASH_COPY_TRACK=2`，PM1 — 默认开启，100% 精确无损）**
   受 `0xbyt4/permalloy`（`src/copy.zig`）启发，在 Splash 原生 `LookupIndex` 上叠加轻量 CPU 游标，在 64-token 窗口内跨过局部修改自动重新对齐原文，并自动记忆重复替换规则（`old → new`）。在代码重命名、修 Bug 重写与 Agent 场景下稳定提升 **+12%～+13% `tok/cycle`**（实测提速最高 **+8.2%**，**零额外内存**，经 `δ=0 / temp=0 / --verify-rows all` 验收 **100% 逐字符一致**）。
6. **缓存优先 MoE 路由（`SPLASH_CACHE_DELTA=0.3`，`SPLASH_CACHE_PREDICT=1`）与可选逐层 Top-K 裁剪（`SPLASH_LAYER_TOPK`）**
   在 Metal MoE 路由核中，仅对已常驻内存的专家在 Top-8 排序时加上微小的 logit 偏置 `δ`，选中后的最终权重仍严格按原始分数计算（完全无偏，且不影响 Prefill）。`δ=0.3` 时命中率高达 **93.6%**，兼顾速度与 100 题零掉点质量；设为 `0` 即完全等价于原版精确路由。此外提供**默认关闭**的可选极速开关 `SPLASH_LAYER_TOPK=6`（仅 Decode 阶段裁剪尾部 2 个低权重专家，可将短/中上下文推至 **46–55 tok/s** 并再砍 **−42%** SSD 读盘，适合闲聊/初稿草拟，严谨编程与推理建议保持默认 Top-8）。
7. **SSD 流式并发调优与 16GB 校准 Strata 风格 Web 面板（`panel/`）**
   - 优化流式并发参数（`kCycleRows=16`、`kAheadReaders=8`、`kPrefillGroupChunks=2`、`SPLASH_AHEAD_CAP=1`）；
   - 按 macOS `reclaimable` 内存自动计算安全预算，提供实时内存/命中率/SSD 监控、流式思考对话页、深/浅色自动切换与 **英文 / 简体中文** 一键切换。

---

## 6. 环境变量与 KV 格式

> **可调环境变量与可自定义 KV Cache 精度格式（`--kv-format` / Web 面板可调）。**

### 6.1 可调环境变量

| 环境变量 | 默认值 | 说明 |
|---|---:|---|
| `SPLASH_CACHE_DELTA` | `0`（CLI）/ `0.3`（面板） | Decode 缓存优先路由偏置 `δ`（`0` = 原版精确，推荐 `0.3`，大于 `0.5` 长回答可能出现重复）。 |
| `SPLASH_CACHE_PREDICT` | `0`（CLI）/ `1`（面板） | 配合 `SPLASH_CACHE_DELTA > 0` 设为 `1`，使预读预测与缓存优先路由保持一致。 |
| `SPLASH_PREFILL_SWAP` | `1` | 阶段 B3：Prefill↔Decode 1:1 内存复用（设为 `0` 可关闭）。 |
| `SPLASH_THIN_KV` | `1`（`>32K`） | H1 无损超薄 KV NVMe 溢出（`0` = 强制全常驻 KV，`1` = 强制开启，即使 `≤32K`）。 |
| `SPLASH_THIN_KV_ROWS` | `16` | 开启 `SPLASH_THIN_KV` 时的热 KV 块缓存行数下限（`16`–`24`，默认 `16` 约 `325 MiB`，严格覆盖 16 行验证最坏上界，低于 `16` 将自动钳位至 `16`）。 |
| `SPLASH_COPY_TRACK` | `2` | PM1 变更感知复制草稿（`0` = 原版前缀树，`1` = 跨修改重对齐，`2` = 重对齐 + 自动替换学习；100% 逐字无损）。 |
| `SPLASH_LAYER_TOPK` | 未设置（`8`） | PM3 可选 Decode 逐层路由专家上限（如 `6` 或 `0-3:8,4-35:6,36-39:8`；有损极速档，日常闲聊可用，写代码/推理建议保持默认 Top-8）。 |
| `SPLASH_AHEAD_CAP` | `1` | Decode 预读层数上限（`1` 在 16GB Mac 上速度最快、读盘最少）。 |
| `SPLASH_LAYER_STATS` | `0` | 设为 `1` 可在退出时打印逐层 decode 专家命中统计。 |

### 6.2 KV Cache 格式支持（`--kv-format` / Web 面板可调）

Sparrow 支持通过命令行 `--kv-format` 或 Web 面板「设置与关于 → KV Cache 格式」自定义 KV 缓存精度：

- **`int8`（默认）**：全模型通用，精度与速度最均衡；配合 **H1 超薄 KV**，即使在 96K–256K 上下文下热 KV 也仅占 ~`325 MiB`。
- **`nvfp4`（`Qwen4-35B-A3B` 原生 4-bit KV）**：对齐 Qwen4 训练期的 4-bit KV 格式，每 token 仅 `6,400 B`（`int8` 为 `11,040 B`），同等内存可多装约 **1.7 倍**上下文，适合 128K–256K+ 超长文档进一步压缩 KV 读取量。
- **`q4_gs32_zpf16`**：`Muse Glimmer 1.5` 专用原生 4-bit KV 格式。
- **`bf16`**：最高精度 16-bit KV（内存占用约为 `int8` 的 2 倍）。

---

## 7. 推荐模型

> **实测与推荐模型（Hugging Face 下载地址、DFlash2 草稿模型与 Unsloth 原生支持）。**

以上 Sparrow `1.9.2` 全部实测数据均使用下表中的精确模型组合：

| 用途 | 模型与量化版本 | Hugging Face 仓库地址 | 磁盘体积 | 说明 |
|---|---|---|---:|---|
| **主模型（实测推荐）** | `Qwen4-35B-A3B` **`AD-IQ2_XS`** GGUF（需下载同一行的 2 个分片：`00001-of-00002.gguf` 与 `00002-of-00002.gguf`） | [`AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF`](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF) | 约 22.6 GiB | 16GB Mac 上速度最优（16K Decode **28.2 tok/s**，短上下文 **37–38 tok/s**）。如需看图可额外下载同仓库的 `mmproj-Qwen4-35B-A3B-BF16.gguf`（约 861 MiB）；日常纯文本建议加 `--language-only` 以多留专家缓存。 |
| **推测解码草稿模型（提速必备）** | `Qwen4-35B-A3B-DFlash2` | [`incoai/Qwen4-35B-A3B-DFlash2`](https://huggingface.co/incoai/Qwen4-35B-A3B-DFlash2) | 约 754 MiB | 使用 `--model` 启动时引擎会自动拉取；也可下载到本地目录后通过 `--draft-model` 指定离线运行。 |
| **Unsloth 全系列模型（原生一等支持）** | `Qwen4-35B-A3B` GGUF（`UD-IQ2_XXS`、`UD-IQ2_XS`、`UD-Q2_K_XL`、`UD-Q4_K_M` 等），以及 `Qwen3.6-35B-A3B`、`Qwen3.8-27B`、`Inkling-2-Mini`、`Mistral 5 Nano` | [`unsloth/Qwen4-35B-A3B-GGUF`](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF) | 视量化而定 | 原生完整支持 Unsloth 全档位 GGUF（`UD-IQ1_S` ～ `UD-Q8_K_XL`）、MLX 与 NVFP4 权重；直接用 `--model unsloth/Qwen4-35B-A3B-GGUF:<VARIANT>` 即可自动拉取并匹配 DFlash2 草稿模型。 |
| **`Agnes-3.1-Flash`（Beta / 实验性支持）** | 48 层 `qwen4exp` GGUF（如 `GSQ-RCO` `IQ2_S` + `Q8_0` PLE，`63.6B` 总参 / `4.4B` 激活） | [`genomechan/Agnes-3.1-Flash-abliterated-GSQ-RCO-GGUF`](https://huggingface.co/genomechan/Agnes-3.1-Flash-abliterated-GSQ-RCO-GGUF) | 约 32.4 GiB | **Beta 实验性支持，可能不稳定**。当前暂无专用 DFlash2 草稿模型，启动时借用 `Qwen4-35B-A3B-DFlash2` 做无损验证（M3 16GB `9216M / 96K` 实测 `18.0–22.6 tok/s`，Prefill `275 tok/s`，专家命中率 `97.3%`）。 |

- **16GB 使用建议**：保持 `--expert-file-cache` **关闭**——在 16GB Mac 存在系统 swap 时，关闭系统页缓存走直接读盘（`F_NOCACHE`）明显更快（实测 `27.56` vs `22.99 tok/s`）。

---

## 8. 上游同步机制

> **持续同步 `paperniuk/splash`（`1.9.x-m1`）版本更新，兼顾官方新特性与 M1/M2 Beta 兼容。**

Sparrow 持续对齐 **[paperniuk/splash](https://github.com/paperniuk/splash)** 的 `1.9.x-m1` 发布线（紧跟官方 `incoai/splash` 并维护 Apple7/8 M1/M2 Metal 算子），同时将 Sparrow 的 16GB 低内存优化维护为清晰可审阅的补丁（[patches/sparrow-1.9.3-m1.patch](patches/sparrow-1.9.3-m1.patch)）。每当 `paperniuk/splash` 发布新的 `1.9.x-m1` 版本时，仓库的自动化检查工作流会自动开 Issue 提醒同步，我们将重放 Sparrow 补丁、完成 M3 精确性与 16GB 速度回归测试并发布包含 M1–M6 通用二进制的新版本。

---

## 9. 开源协议与致谢

> **Apache License 2.0 开源协议，以及对启发 Sparrow 的开源项目与研究社区的郑重致谢。**

本项目基于 **[Apache License 2.0](LICENSE)** 开源，详见 [NOTICE](NOTICE) 与 [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES)。Sparrow 的各项低内存优化离不开开源社区众多优秀项目与研究者的启发与积累，特此郑重致谢：

- **[incoai/splash](https://github.com/incoai/splash)** *（Apache 2.0）* — 底层核心推理引擎、Metal 4 / MPP 算子、ARC 专家缓存淘汰、SSD 流式专家加载以及 [DFlash2](https://huggingface.co/incoai/Qwen4-35B-A3B-DFlash2) 推测解码框架。
- **[paperniuk/splash](https://github.com/paperniuk/splash)** *（Apache 2.0）* — 提供了面向 Apple7/8（M1/M2）的原生 `simdgroup_matrix` / 寄存器分块 Metal 算子与 `1.9.x-m1` 上游同步线，使 Sparrow 能够以单份通用安装包同时支持 M1–M6。
- **[ashhart/HKV (HorizonKV)](https://github.com/ashhart/HKV)** *（MIT）* — 启发了 **H1（`SPLASH_THIN_KV`）** 面向 `Qwen4-35B-A3B` 的 O(1) 超薄 GPU KV 溢出至 NVMe 思路（为 MoE 专家净腾出 ~750+ MiB 并解锁 256K 上下文），以及 **H2** 持久化冷会话（`--persistent-cache`）工作流。
- **[0xbyt4/permalloy](https://github.com/0xbyt4/permalloy)** *（MIT）* — 启发了 **PM1（`SPLASH_COPY_TRACK`）** 变更感知与替换学习复制推测草稿（`src/copy.zig`），以及 **PM3（`SPLASH_LAYER_TOPK`）** 可选 Decode 逐层 MoE Top-K 裁剪（`PERMALLOY_LAYER_PICKS`）。
- **[IPADS-SAI/Mobiinfer-Android](https://github.com/IPADS-SAI/Mobiinfer-Android)** — 启发了 **阶段 B3（`SPLASH_PREFILL_SWAP`）Prefill↔Decode 内存复用**（decode 阶段收回 prefill 专用缓冲扩容专家槽，参考 [PR #92](https://github.com/IPADS-SAI/Mobiinfer-Android/pull/92)），以及跨层预读带宽控制（`SPLASH_AHEAD_CAP`）与逐层未命中统计（`SPLASH_LAYER_STATS`）。
- **[Layr-Labs/mlxfast-qwen4-35b-a3b-engine](https://github.com/Layr-Labs/mlxfast-qwen4-35b-a3b-engine)** *（Yukon Qwen4-35B-A3B 社区优化赛，如 [#1100](https://github.com/Layr-Labs/mlxfast-qwen4-35b-a3b-engine/pull/1100)、[#1123](https://github.com/Layr-Labs/mlxfast-qwen4-35b-a3b-engine/pull/1123)、[#1148](https://github.com/Layr-Labs/mlxfast-qwen4-35b-a3b-engine/pull/1148)、[#1162](https://github.com/Layr-Labs/mlxfast-qwen4-35b-a3b-engine/pull/1162) 等）* — 启发了大工作区内存复用、KV 预留审计（催生了 **阶段 B2** 闲置 spill 预留回收）以及严格的 `temperature=0` 逐位/逐字符一致性验收纪律。
- **[beamivalice/sushi](https://github.com/beamivalice/sushi)（`--expert-cache-bias`）** — 启发了 **缓存优先 MoE 路由（`SPLASH_CACHE_DELTA` / `SPLASH_CACHE_PREDICT`）**，在 decode 选 Top-8 专家时略微偏向已常驻内存的专家，同时保持选中专家权重完全无偏。
- **[erfanzar/inferrax](https://github.com/erfanzar/inferrax)** — 为专家缓存硬顶、SLRU 与 ARC 淘汰对比、DFlash2 自适应验证深度以及延迟回滚机制的源码核对提供了重要参考。
- **[raullenchai/Rapid-MLX](https://github.com/raullenchai/Rapid-MLX)** *（Apache 2.0）* — 启发了 Sparrow 的一键接入 DeepSeek Harness（`dsh 0.2+` Cordis patch）与多 Agent 配置向导（`panel/agents.py`）、按本机内存自动分档推荐模型、发版前多协议工具调用冒烟测试（`dev/smoke_agents.py`）以及混合架构前缀缓存审计清单。
- **Strata** — 为 Sparrow 独立双语 Web 控制与监控面板（`panel/`）提供了界面视觉布局灵感。
- **模型与量化社区** — 感谢 **Qwen 团队**（[`Qwen/Qwen4-35B-A3B`](https://huggingface.co/Qwen/Qwen4-35B-A3B)）、**AtomicChat**（[`AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF`](https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF)）、**Inco / RadixArk / z-lab**（[`incoai/Qwen4-35B-A3B-DFlash2`](https://huggingface.co/incoai/Qwen4-35B-A3B-DFlash2)）与 **Unsloth**。
