# E3: one invocation per session or one per tool call? (2026-12-04)

**Status:** planned. Hypotheses and decision rules below were written before any run.

## Question
An agent's tool calls that share state (a code workspace) can run
- **one-call:** the whole session in one invocation; the function stays alive while the model thinks, and that idle time is billed;
- **per-step:** one invocation per tool call; the workspace is saved to and loaded from object storage between calls (D5), and the model's thinking time is not billed.

How do billed time and end-to-end time of the two modes change with the length of the model's turns, and where is the break-even? This is Copik's core question (midterm: "a function idle waiting for the model is the opposite of serverless").

## Setup
- Benchmark `720.code-exec` (Ahmet), size `large`, SeBS local backend, warm containers; code at `agentic/integration` 3a5faec3.
- Trace `agentic/trace_code_fix_add.json` (synthetic, `kind: synthetic`): fix a bug in `click-8.1.7`. 4 LLM turns, 7 tool steps in one session `ws` (install deps, run tests, grep + read in parallel, patch, run tests, lint). Inside the session there are 2 LLM turns (steps 4 and 7, 1.55 s at scale 1); the first and last turn are outside and are waited on the client in both modes.
- **Model-wait axis:** `--latency-scale s` ∈ {0, 0.25, 0.5, 1, 2, 4, 8} (recorded waits × s), plus one realistic point: the same trace with its LLM waits replaced by E1's median latency per turn number (turns 1–4: 2.02, 3.84, 4.99, 6.23 s; inside the session 8.83 s) → `agentic/traces/code-fix-add.e1-waits.json`.
- Each point: both modes (`--session-mode one-call | per-step`), 3 repetitions.
- **Billed time** = sum of the wall time of all invocations as seen by the client (`tool_s` in the replay output); this is what a platform bills, times the memory size (256 MB, the same for both modes). **End-to-end** = `total_s`.
- No cold starts: locally all calls hit a warm container. Cold starts are E4 (GCP).

Script: `2026-12-04_session-vs-per-step.py`. Raw outputs: `data/2026-12-04_session-vs-per-step/`.

## Hypotheses (written before running)
Model, from the first measurement at s = 1 (README, 2026-11-18: one-call billed 5.06–5.09 s, end-to-end 6.22 s; per-step billed 3.91–4.09 s, end-to-end 6.67 s):
- one-call billed ≈ 3.54 s of tool work + 1.55 s × s of model waits inside the invocation;
- per-step billed ≈ 4.0 s, **independent of s** (the waits happen on the client);
- per-step end-to-end is ≈ 0.45 s slower than one-call at every s (state save/load on the critical path).

**H1 (break-even).** One-call is cheaper only when the model is almost instant: break-even at s ≈ 0.3 (in-session waits ≈ 0.46 s), predicted between s = 0.2 and 0.5. Per-step billed time does not grow with s (within ±10% across the sweep).

| s | 0 | 0.25 | 0.5 | 1 | 2 | 4 | 8 | E1 waits |
|---|---|---|---|---|---|---|---|---|
| one-call billed (pred.) | 3.5 s | 3.9 s | 4.3 s | 5.1 s | 6.6 s | 9.7 s | 15.9 s | 12.4 s |
| per-step billed (pred.) | 4.0 s | 4.0 s | 4.0 s | 4.0 s | 4.0 s | 4.0 s | 4.0 s | 4.0 s |

**H2 (realistic waits).** With E1's model latencies, per-step bills about **3×** less than one-call (predicted 2.5–3.5×), and its end-to-end time is at most **5%** longer (≈ 0.45 s on ≈ 21 s).

*Rule:* if per-step bills ≥ 2× less than one-call at E1 waits **and** is < 10% slower end to end, the report's headline recommendation is "one invocation per tool call, state in storage", and E4 checks on GCP whether cold starts (up to 7 per session instead of 1) cancel that advantage. If the ratio is < 2× or the slowdown ≥ 10%, break the per-step overhead down (download, extract, save, upload) before any cloud run.

**H3 (where per-step pays).** Per-step's extra billed time (≈ 0.46 s at s = 1) is mostly workspace restore on every call: download + extract ≈ 30–90 ms × 7 calls ≈ 0.35 s, i.e. **≥ 60%** of the overhead; saving (save + upload ≈ 40–55 ms, only after the 2 workspace-changing steps) is ≤ 25%. Per-call numbers from the 2026-11-18 per-step run.

## Known limitations (before running)
- The tool sequence is synthetic (Ahmet's trace); only the model waits come from real recordings (E1).
- Warm containers only. With a cold start per call, per-step pays the most; that is the open question for E4.
- Billed time is approximated by client-side wall time; platforms round up (e.g. to 1 ms or 100 ms) and add their own overhead.
- Object storage is local (S3-compatible container on the same machine): cloud storage latency will make per-step slower.

## Results
*(to be filled after the runs)*

## Verdict
*(H1 / H2 / H3: right or wrong, and why)*

## Next
*(to be filled)*
