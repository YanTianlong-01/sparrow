# Sparrow 16GB Low-Memory Optimizations & Benchmarks

This document summarizes the architecture and measured impact of Sparrow's modifications on top of upstream **Splash 1.9.2** when running **`Qwen4-35B-A3B` (`IQ2_XS` GGUF + DFlash2 draft)** on a **16GB unified-memory Apple M3 MacBook Air** (10-core GPU, fanless, macOS 27.0.1).

## 1. Bottleneck Analysis on 16GB Macs

`Qwen4-35B-A3B` has 256 routed MoE experts per layer (top-8 active per token). Even quantized to `IQ2_XS` (~12–13 GB on disk), the full model cannot sit completely inside a 16GB Mac alongside macOS and everyday applications.

Splash already solves this via SSD-streamed MoE experts + DFlash2 speculative decoding. However, on a 16GB Mac running real background apps (where macOS regularly enters `warning` memory pressure with several GB of swap), two bottlenecks dominate decode latency:

1. **Expert cache starvation**: With a practical `--max-memory 7424M` budget (~5.8 GB actual peak footprint), fewer than 16–21% of MoE experts remain resident in unified memory, causing heavy SSD reads every decode cycle.
2. **Unused prefill & spill reservations**: Reservations sized for peak prefill scratch or unbounded context spill sit idle during decode while `ExpertStore` cannot expand elastic chunks under macOS `warning` memory pressure.

## 2. Sparrow Modifications (20 Engine Files)

All engine changes are exported cleanly in [patches/sparrow-1.9.2.patch](../patches/sparrow-1.9.2.patch):

### A. Stage B2 — Spill-Reserve Reclamation to Floor (`StreamedMemoryPlan.cpp`)
- When `--max-context` (e.g. `96K`) fits completely within resident KV cache, Sparrow skips unused `planSpill()` reservations (~683 MiB) and sets `plan.expertFloorShare = 1.0`.
- Effect: 100% of planned expert slots are locked into the resident floor instead of elastic chunks that macOS `warning` pressure prevents from expanding.

### B. Stage B3 — Prefill↔Decode 1:1 Memory Borrowing (`SPLASH_PREFILL_SWAP=1`)
- Files: `RuntimeArenas.{hpp,cpp}`, `StepScratch.hpp`, `QwenTarget.{hpp,cpp}`, `Qwen4Steps.{hpp,cpp}`, `Qwen4ExpTarget.{hpp,cpp}`, `ExpertStore.{hpp,cpp}`, `ModelFactory.{hpp,cpp}`, `RuntimeResources.mm`, `Runtime.cpp`.
- Moves tiny 512 B RoPE inverse frequency tables into `DecodeArena` so prefill-only scratch (`~463.1 MiB` on Splash 1.9.2) can be safely released via `releasePrefill()` during regular decode (when no multi-pass prefill is paused) and lent 1:1 to `ExpertStore::growDecodeBorrow()`.
- Before any subsequent prefill step, `releaseDecodeBorrow()` shrinks the decode-only elastic chunks back (~56 ms on 1.9.2) and `restorePrefill()` recreates prefill scratch.
- **Safety guard**: `Runtime::borrowReply()` returns `{}` while `hasDecodeBorrow()` is active, preventing a `ReplyDraft` from aliasing a released `prefillArena` under `HostPressure`.
- **Measured gain on 1.9.2 (16K, `δ=0.3`, `cap=1`)**:
  - Decode expert slots: `2,154 (21.0%) → 2,644 (25.8%)` (+490 slots, **zero extra peak RAM**)
  - Decode hit rate: `86.08% → 89.64–90.25%`
  - Decode SSD reads (2 runs): `23.18 GB → 17.55–17.66 GB` (**−24%**)
  - Decode speed: `25.38 → 27.56 tok/s` (**+8.5%**)

### C. Cache-Aware MoE Decode Routing (`SPLASH_CACHE_DELTA`, `SPLASH_CACHE_PREDICT`)
- Files: `MoE.h`, `moe.metal`, `MoE.{hpp,cpp}`, `ExpertStore.cpp`.
- During decode, experts present in `slot_table` receive a small additive logit bonus `δ` during top-8 selection; gating/softmax weights for the selected experts remain computed from the **original unbiased logits**. Prefill routing is completely unchanged.
- At `δ=0.3`, decode expert hit rate rises to ~90% with strong output quality; `δ=0` restores exact upstream routing.

### D. Streaming Concurrency & Decode Read-Ahead Cap (`SPLASH_AHEAD_CAP`)
- `kCycleRows = 16`, `kAheadReaders = 8`, `kPrefillGroupChunks = 2`.
- Decode read-ahead cap defaults to `1` (matching Splash 1.9.2's own single-layer decode read-ahead), which on 1.9.2 + 2,644 slots beats `cap=6` (`27.56` vs `25.28 tok/s`) while cutting SSD reads by **37%** (`17.6` vs `24.2 GB` per 2 runs).

### E. H1 — Lossless Thin-KV NVMe Spilling (`SPLASH_THIN_KV=1` default for `>32K`, inspired by `ashhart/HKV`)
- Files: `Model.hpp`, `ModelDescriptor.mm`, `KvBlockCache.cpp`, `StreamedMemoryPlan.cpp`, `NativeArguments.cpp`.
- Deduplicates `KvBlockCache` miss keys across speculative verify rows before checking slot capacity, compacts `SparseKvShape::cacheRows` from upstream's `24` rows (`487 MiB`) → exact `verifyRows` = `16` rows (`325 MiB`, overflow-proof even when all 16 verify rows attend to disjoint spilled blocks; originally `6` rows / `162 MiB` in earlier builds, raised to `16` in Issue #8 fix), trims resident KV allowance to `4K` + `512`-token hot window, and stacks cleanly with Stage B3 (`expertLentBytes=0`, `expertFloorShare=1.0`).
- **Measured gain at `7424M` (`IQ2_XS`, `δ=0.3`, 100% bit-exact lossless at `δ=0, temp=0, --verify-rows all`)**:
  - 96K decode expert slots: `2,644 (25.8%) → 3,397 (33.2%)` (+753 slots)
  - 16K decode mean: `26.02 → 28.20 tok/s` (`28.57 / 27.83`, **2.30×** stock Splash 1.9.2), expert SSD read `9.23 → 6.56 GB/reply` (−29%)
  - 32K decode mean: `22.74 → 24.40 tok/s` (`26.76 / 22.43`, **2.67×** stock Splash 1.9.2), expert SSD read `8.75 → 6.15 GB/reply` (−30%)
  - 256K context unlocked: **`3,158 (30.8%)`** slots, **`27.90 tok/s`**, **`6.41–6.42 GB`** peak RAM
  - Spilled KV block cache hit rate: **93.1%–95.6%** (`157–265 MB/reply`, zero lossy `refresh_interval` needed).

### F. H2 — Persistent Cold Sessions (`--persistent-cache`)
- Tested across full process kill & restart on 16K prompt: cold TTFT `48.81 s` (216 MiB on disk) → resumed after full restart **`1.01 s` TTFT (48.3× faster, 99.8% prefix hit from disk)**. Enabled by default in Sparrow Web Panel.

## 3. Fair Head-to-Head & Ablation Summary (16GB M3 Air, `7424M / 96K`, `IQ2_XS` + DFlash2)

### Same-Session Head-to-Head: Official Stock Splash 1.9.2 vs. Sparrow 1.9.2

| Test Run | Engine / Config | Context | Decode Slots | Prefill (tok/s) | Per-Run Decode (tok/s) | Decode Mean | Hit Rate | SSD Read / Reply | Peak RAM |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `stock192-1k` | Official Splash 1.9.2 (unmodified) | ~0.7K | 1,306 (12.8%) | 199.0 | 13.42 / 13.33 / 14.27 | **13.66** | 53.12% | 34.06 GB | 5.27 GB |
| `sparrow192-1k-exact` | Sparrow 1.9.2 (`δ=0`, B2+B3, bit-exact) | ~0.7K | 2,644 (25.8%) | 231.6 | 18.95 / 19.42 / 19.85 | **19.40** | 77.18% | 18.94 GB | 5.67–5.68 GB |
| **`sparrow192-1k-d03`** | **Sparrow 1.9.2 (`δ=0.3`, B2+B3, default)** | **~0.7K** | **2,644 (25.8%)** | 220.4 | **26.73 / 29.57 / 29.20** | **28.44** | **90.68%** | **8.68 GB** | **5.67–5.68 GB** |
| `stock192-16k` | Official Splash 1.9.2 (unmodified) | 16K | 1,306 (12.8%) | 324.0 | 12.31 / 12.22 | **12.26** | 51.57% | 38.41 GB | 5.35–5.49 GB |
| `sparrow192-16k-exact` | Sparrow 1.9.2 (`δ=0`, B2+B3, bit-exact) | 16K | 2,644 (25.8%) | 294.3 | 17.94 / 12.92 | **15.02** | 73.45% | 22.04 GB | 5.75–5.84 GB |
| **`sparrow192-16k-d03`** | **Sparrow 1.9.2 (`δ=0.3`, B2+B3, default)** | **16K** | **2,644 (25.8%)** | 293.5 | **27.22 / 24.92** | **26.02** | **89.47%** | **9.23 GB** | **5.75–5.84 GB** |
| `stock192-32k` | Official Splash 1.9.2 (unmodified) | 32K | 1,306 (12.8%) | 279.4 | 7.97 / 10.73 | **9.15** | 53.34% | 40.28 GB | 5.53–5.62 GB |
| **`sparrow192-32k-d03`** | **Sparrow 1.9.2 (`δ=0.3`, B2+B3, default)** | **32K** | **2,644 (25.8%)** | 254.4 | **24.78 / 21.01** | **22.74** | **90.52%** | **8.75 GB** | **5.92–6.01 GB** |

### Component Ablations (`7424M / 96K`, `IQ2_XS` + DFlash2)

| Test Run | Variant / Flags | Decode Slots | Prefill (tok/s) | Decode r1 / r2 (tok/s) | Decode Mean | Hit Rate | 2-Run SSD Read | Peak RAM |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `m190-16k-ref` | 1.9.0 + B2+B3 + `cap=6` | 2,638 (25.0%) | 275.6 | 23.17 / 20.04 | 21.73 | 90.23% | 26.93 GB | 5.85–5.93 GB |
| `m192-16k-noswap` | 1.9.2 + B2 + `swap=0` + `cap=1` | 2,154 (21.0%) | 295.4 | 24.38 / 26.11 | 25.38 | 86.08% | 23.18 GB | — |
| `m192-16k-cap6` | 1.9.2 + B2+B3 + `cap=6` | 2,644 (25.8%) | 294.7 | 30.23 / 21.29 | 25.28 | 89.70% | 24.23 GB | — |
| `m192-16k-fcache` | 1.9.2 + B2+B3 + `--expert-file-cache on` | 2,644 (25.8%) | 294.6 | 24.73 / 21.03 | 22.99 | — | 18.46 GB | — |
| **`m192-smoke-16k`** | **1.9.2 + B2+B3 + `cap=1` (default)** | **2,644 (25.8%)** | **308.6** | **29.53 / 25.16** | **27.49** | **90.25%** | **17.55 GB** | **5.75–5.85 GB** |
| **`m192-16k-cap1`** | **1.9.2 + B2+B3 + `cap=1` (default)** | **2,644 (25.8%)** | **305.7** | **28.15 / 26.35** | **27.56** | **89.64%** | **17.66 GB** | **5.75–5.85 GB** |
| **`m192-32k-cap1`** | **1.9.2 + B2+B3 + `cap=1` (default)** | **2,644 (25.8%)** | **261.4** | **22.35 / 20.53** | **21.64** | **90.48%** | **17.76 GB** | **5.92–6.02 GB** |

### 100-Problem Intelligence & Short-Context Speed Audit (`δ=0` vs. `δ=0.3`, `7424M / 96K`)

| Suite | Config | Auto-Graded | Manually Audited | Avg Decode Speed | Total Time | 100-Req SSD Read / Hit Rate |
|---|---|---:|---:|---:|---:|---|
| HumanEval-60 (`none` thinking) | `δ=0` (exact) | 51/60 (85.0%) | 51/60 (85.0%) | 24.4 tok/s | 525.2 s | 1,972.5 GB / 72.19% (`work 649.3 s`) |
| **HumanEval-60** (`none` thinking) | **`δ=0.3` (default)** | **53/60 (88.3%)** | **53/60 (88.3%)** | **37.2 tok/s (+52%)** | **340.5 s** | **537.9 GB / 93.39% (`work 162.3 s`, −73% SSD)** |
| MATH-500-40 (L1–L5, `low` thinking) | `δ=0` (exact) | 37/40 (92.5%) | 39/40 (97.5%) | 27.2 tok/s | 810.3 s | *(same 100-req session, peak 5.80 GB)* |
| **MATH-500-40** (L1–L5, `low` thinking) | **`δ=0.3` (default)** | 35/40 (87.5%) | 37/40 (92.5%) | **38.2 tok/s (+40%)** | **615.5 s** | *(same 100-req session, peak 5.80 GB)* |

- Combined 100-problem score: **90/100 vs. 90/100** (manually audited; **88/100 vs. 88/100** auto-graded) — confirming virtually zero capability loss at `δ=0.3` while achieving **37.2–38.2 tok/s** on short/medium prompts and saving **1.43 TB** of SSD reads across 100 requests.

### PM1 (`SPLASH_COPY_TRACK=2`, Default ON) & PM3 (`SPLASH_LAYER_TOPK`, Optional)
- **PM1 (Change-Tracking Copy-Drafting, 100% Bit-Exact)**: Ports `0xbyt4/permalloy`'s `CopyTrack` cursor (`src/copy.zig`) into `LookupIndex` (`LookupProposals.hpp/.cpp`, decode-only zero prefill overhead). Verified **100% character-identical** at `δ=0, temp=0, --verify-rows all` (756/756 chars). On code-editing workloads (`rename_file` / `bugfix_rewrite`), lifts speculative throughput by **+12.0% to +13.3% `tok/cycle`** (`9.2 → 10.3` and `10.15 → 11.5 tok/cycle`, up to **+8.2%** faster decode) with zero regression on non-copying code.
- **PM3 (Optional Decode-Only Per-Layer Top-K Pruning, Default OFF)**: Implemented with zero buffer stride changes in `moe.metal` + `MoE.cpp` via `0xFFFFFFFFu` sentinel slots (`ExpertStore` and `moe_combine` automatically skip pruned slots; prefill stays full Top-8). On the full 100-problem `HumanEval-60 + MATH-500-40` audit (`SPLASH_LAYER_TOPK=6`, `δ=0.3`, H1+B3), `Top-6` reached **54.6 tok/s** on HumanEval and **46.1 tok/s** on MATH-500 (**96.95%** expert hit rate, **309.7 GB** total SSD read = **−42.4%** vs Top-8 `δ=0.3`, `work_ms` **80.0 s** = **−50.7%**), but scored **85/100 auto / 86/100 audited** vs **88/100 auto / 90/100 audited** for Top-8 (`HumanEval-60` `50/60` vs `53/60` with occasional syntax glitches). Therefore `SPLASH_LAYER_TOPK` is kept **off by default** as an opt-in turbo knob for casual chat/drafting.

### Things Tested and Intentionally Kept Off / Native
- **Guarded lenient/bend sampling (`SPLASH_DRAFT_BEND`, PM2)**: Tested `B=2.0/4.0` with `top1_prob < 0.7` and repeat guards at `temp=0.8`; because Splash's DFlash2 already uses a multi-branch verify tree with shared Gumbel-max coupling, `tok/cycle` moved `<2%` (`2.0–2.3` vs `2.1–2.3`). Not merged.
- **`--expert-file-cache on`**: Slower on 16GB Macs with active swap (`22.99` vs `27.56 tok/s`); keep off.
- **Prefill GPU/SSD overlap tuning** *(audited against `erfanzar/inferrax`)*: Prefill GPU active time is already 99.6% of wall time (`work_ms` < 10%); keep native.
- **Speculative verify width (`CostLine::choose`) & deferred rollback** *(audited against `erfanzar/inferrax` and `Layr-Labs/mlxfast-qwen4-35b-a3b-engine`)*: Splash's native cost model automatically widens `rows/cyc` once B3 lowers `work_ms`, and Splash already implements deferred rollback via parity-swapped GDN cells; keep native.

## 4. Open-Source Attribution & Inspiration

- **Core engine**: [incoai/splash](https://github.com/incoai/splash) (Apache-2.0)
- **H1 (`SPLASH_THIN_KV`) thin-KV NVMe spilling & H2 persistent cold sessions**: Inspired by [ashhart/HKV (HorizonKV)](https://github.com/ashhart/HKV) (MIT)
- **PM1 (`SPLASH_COPY_TRACK`) change-tracking copy-drafting & PM3 (`SPLASH_LAYER_TOPK`) optional per-layer decode Top-K**: Inspired by [0xbyt4/permalloy](https://github.com/0xbyt4/permalloy) (MIT)
- **Stage B3 (`SPLASH_PREFILL_SWAP`) & decode prefetch / per-layer miss analysis**: Inspired by [IPADS-SAI/Mobiinfer-Android](https://github.com/IPADS-SAI/Mobiinfer-Android) ([PR #92](https://github.com/IPADS-SAI/Mobiinfer-Android/pull/92))
- **Stage B2 memory reservation audit & bit-exactness discipline**: Inspired by [Layr-Labs/mlxfast-qwen4-35b-a3b-engine](https://github.com/Layr-Labs/mlxfast-qwen4-35b-a3b-engine) (Yukon Qwen4-35B-A3B benchmark community)
- **Cache-aware MoE decode routing (`SPLASH_CACHE_DELTA`)**: Inspired by [beamivalice/sushi](https://github.com/beamivalice/sushi) (`--expert-cache-bias`)
- **Cache eviction / speculative verify & rollback audit**: Informed by [erfanzar/inferrax](https://github.com/erfanzar/inferrax)
- **Web UI design**: Inspired by Strata

- **Agent Harness setup & hybrid prefix-cache audit**: Inspired by [`raullenchai/Rapid-MLX`](https://github.com/raullenchai/Rapid-MLX) (DeepSeek Harness `dsh 0.2+` Cordis patch integration, pre-release multi-protocol tool-calling smoke tests in `dev/smoke_agents.py`, and hybrid GDN/full-attention multi-turn prefix-cache audit discipline).

---

## Hybrid GDN + Full-Attention Multi-Turn Prefix Cache Audit Notes

`Qwen4-35B-A3B` combines 30 GatedDeltaNet (recurrent state) layers with 10 full-attention KV layers. Unlike pure-attention KV caches, recurrent GDN state cannot be arbitrarily trimmed backward by a single token. Drawing from Rapid-MLX's 16–32GB agent-session prefix-cache analysis (`2026-09-27-agent-session-prefix-cache.md`), keep these four audit checks in mind when debugging unexpected `cached=0` re-prefills in long Agent Harness sessions (DeepSeek Harness, Claude Code, Codex, OpenCode):

1. **Session state vs. cache budget**: Verify in the Monitor tab (`Prefix & session cache`) that `state_bytes + state_disk_bytes` fits cleanly without triggering immediate `state_evictions`.
2. **Boundary-only snapshots vs. dual-entry eviction**: Multi-turn tool loops re-render the generation boundary every turn, so only message-boundary checkpoints are reusable; duplicate N-token full-prompt snapshots can evict the reusable boundary snapshot under tight LRU budgets.
3. **Stable history rendering (`preserve_thinking`)**: Ensure the client does not mutate earlier turns or strip `reasoning_content` inconsistently mid-session, which invalidates GDN state from the first differing token onward.
4. **Persistent cache flush on unload (`--persistent-cache`)**: Allow clean shutdown (`Unload` / `SIGINT`) rather than `SIGKILL` so SSD prefix state flushes completely for ~1 s cold resume.
