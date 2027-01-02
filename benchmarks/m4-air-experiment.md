# M4 Air, 16 GiB: expert read-ahead and Metal event waits

Measured on `48f6a57` with Qwen4-35B-A3B Ora 3.5 bpw, DFlash2, INT8 KV, a 9 GiB cap and vision loaded. Both builds ran with 288K configured context, cache bias 0.5 and one speculative expert per layer. No full-window test was performed.

The change removes the sort for single-read read-ahead, skips speculative reads whose predicted expert is below the mean route weight, avoids router prediction when read-ahead is disabled, and blocks on the Metal shared event after 350 us of polling instead of 5 ms. The test fixture now uses the engine's 16-row staging size and a loan too small to add a chunk.

| Run order | tok/s | CPU % of one core | GPU % | Engine peak MiB | Expert GiB | System W |
|---|---:|---:|---:|---:|---:|---:|
| Stock | 32.45 | 43.9 | 92.9 | 7831 | 56.75 | 15.9 |
| Candidate | 30.87 | 15.6 | 90.2 | 7831 | 56.27 | 15.8 |
| Candidate | 28.61 | 19.9 | 91.4 | 7831 | 56.34 | 20.1 |
| Stock | 27.54 | 44.1 | 89.6 | 7831 | 56.34 | 16.1 |

Each run used a new server and prefix cache, one warmup, three greedy 256-token speed prompts (Python, prose, TypeScript; thinking off), then eight answer checks. Speed is the mean of per-request streaming rates after first token. Seven checks used low reasoning; one retrieved a code from 4,981 input tokens. Both builds passed all value checks, ignoring formatting.

CPU is sampled for the process group. GPU utilization and battery-controller SystemLoad are system-wide. Expert reads are engine counts including prefill, not physical SSD telemetry. macOS reported fair thermal state throughout the comparison. Stock speed changed by 15% between runs. The candidate reduced sampled CPU use; it did not show a speed, power, memory or quality improvement, so those remain open.
