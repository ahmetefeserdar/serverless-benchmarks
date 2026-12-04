# E1: Muse latency and agent variation (2026-12-02)

**Status:** done. **Type:** calibration run. No hypothesis was written before the run; the
numbers here are the baseline for the hypotheses of later experiments.

## Question
1. How long does one LLM turn take with a hosted model, and how much does it vary?
2. Does the same model, on the same task, call tools differently from run to run?

## Setup
| | |
|---|---|
| model | `muse-spark-1.3-contributor` via `https://api.meta.ai/v1` (D7) |
| harness | our minimal loop, `agentic/record.py` (max 10 turns) |
| task | "What is serverless computing and how does it differ from cloud computing in general? Use Wikipedia." |
| runs | 20 (`muse-webfetch-001.json`, `muse-webfetch-001-r02.json` … `-r20.json`) |
| tool | `710.web-fetch`, size `test`, SeBS local backend, one container |
| machine | laptop, Docker; code at `agentic/integration` 5ab92ff8 |
| pages | `Serverless_computing` (oldid 1375122930), `Cloud_computing` (oldid 1382131775), `Function_as_a_service` (no oldid in manifest) |

Commands:
```bash
sebs storage start all configs/storage.json --output-json out_storage.json
sebs local start 710.web-fetch test out_benchmark.json --config configs/example.json \
  --storage-configuration out_storage.json --deployments 1 --architecture x64
# key and model come from the environment (D8)
python3 agentic/record.py "<task>" out_benchmark.json agentic/traces/muse-webfetch-001-rNN.json
python3 agentic/replay.py agentic/traces/muse-webfetch-001.json out_benchmark.json \
  --repeat 3 --out agentic/results/muse-webfetch-001.local.json
```

## Results

**LLM turn latency** (78 turns over 20 runs):

| statistic | value |
|---|---|
| median | 4.00 s |
| 5th / 95th percentile | 1.73 s / 8.08 s |
| max | 10.07 s |
| first turn, median (range) | 2.02 s (1.63–4.80 s) |

**Latency grows with the turn number** (the context grows as pages are read):

| turn | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---|---|---|---|---|---|
| runs reaching it | 20 | 20 | 18 | 12 | 5 | 3 |
| median latency | 2.02 s | 3.84 s | 4.99 s | 6.23 s | 6.22 s | 7.87 s |

**Agent behaviour varies a lot for one task:**
- LLM turns per run: 2 to 6 (median 4).
- Tool calls per run: 2 to 7 (2 calls: 2 runs, 3: 5, 4: 3, 5: 4, 6: 5, 7: 1).
- Pages fetched over all runs: `Cloud_computing` 56, `Serverless_computing` 29, `Function_as_a_service` 3. Long pages are read in several chunks (`start_index`), so the same page is fetched repeatedly.

**Tokens and cost:** 367,455 input and 43,256 output tokens in total, about $0.045 at $0.10 / $0.20 per 1M.

**Replay of run 1** (3 repetitions; raw output `results/muse-webfetch-001.local.json` is git-ignored, regenerate with the replay command above): 16.5 s per run, of which the replayed LLM waits are 15.3 s (92%) and tool calls 1.1–1.3 s (7–8%). Per tool call: 0.16–0.50 s in the function, 0.78 s end to end for the first parallel pair (one cold start).

## Interpretation
- The model, not the tools, dominates wall time: ~4 s per turn against well under 1 s per tool call. A function that stays alive through the agent's whole run is idle about 90% of the time. This is the argument for one invocation per tool call, and the reason the cost of that split (cold starts, state transfer) is the central question.
- Hosted latencies are 10–100× lower than the laptop model's (D6), so the Ollama traces should not be used for timing results.
- The variation between runs is useful for the benchmark (Copik: heterogeneity is wanted), but means results must be reported over many traces, not one.

## Limitations
- `record.py` does not stream, so a turn is one number; time to first token and per-token time are not separated. Needed if the LLM replay endpoint should sample them separately.
- One task, one tool, one model. Latency was measured from one laptop over one afternoon.
- `Function_as_a_service` has no `oldid` in the snapshot manifest, so its revision is not pinned.

## Next
- Feed this latency distribution (by turn number) into the LLM replay delays (D10, step B).
- E2 (planned): pseudo-internet latency profiles × one-call / per-step replay. The hypothesis is written before running.
