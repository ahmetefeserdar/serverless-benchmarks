# E3: one invocation per session or one per tool call? (2026-12-04)

**Status:** done (2026-12-04). Hypotheses and decision rules were committed before any run (56ae9e8e).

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
- Laptop numbers: absolute times (tool work, storage) are specific to this machine; the billed model waits are not. Local runs give the mechanism and a lower bound for per-step's overhead; absolute numbers and cold starts come from GCP (E4).

## Results
Script: `2026-12-04_session-vs-per-step.py`. Raw outputs: `data/2026-12-04_session-vs-per-step/`
(one file per point, mode and repetition; `summary.json` with medians and the machine state logged
before every replay).

### Run 1 (discarded): throttled on battery
The first run (13:31–13:41, files in `data/.../run1-battery/`, modes not alternated) slowed down by
~1.8× from the third repetition at s = 4 to the end: `run_tests` 0.77 s → 1.4 s, in both modes. The
laptop was on battery with CPU energy preference `balance_power`. A CPU micro-test took 1.16 s on
battery and 0.69–0.83 s plugged in. Points before the slowdown agree with run 2 within 2%.
**Fix:** run 2 plugged in (`balance_performance` for every replay), modes alternating per repetition,
machine state logged. Rule for all later experiments: plugged in, state logged.

### Run 2 (reported)
Plugged in, 2026-12-04 afternoon, `720.code-exec` size `large`, warm container, 3 repetitions per
point and mode (medians; repetitions within ±4%).

| model-wait scale s | 0 | 0.25 | 0.5 | 1 | 2 | 4 | 8 | E1 waits |
|---|---|---|---|---|---|---|---|---|
| one-call billed | 2.01 s | 2.43 s | 2.82 s | 3.63 s | 5.15 s | 8.25 s | 14.45 s | **10.87 s** |
| per-step billed | 2.20 s | 2.24 s | 2.26 s | 2.27 s | 2.29 s | 2.28 s | 2.25 s | **2.25 s** |
| one-call end-to-end | 2.01 s | 2.71 s | 3.38 s | 4.75 s | 7.39 s | 12.73 s | 23.41 s | **19.13 s** |
| per-step end-to-end | 2.20 s | 2.91 s | 3.59 s | 4.94 s | 7.63 s | 12.96 s | 23.61 s | **19.33 s** |

- **One-call billed grows linearly with the model waits:** 2.01 s + 1.555 s × s (the in-session waits
  are 1.55 s × s). Every second the model thinks inside the session is billed.
- **Per-step billed is flat:** 2.20–2.29 s over the whole sweep (±2%).
- **Break-even** at s ≈ 0.15 (in-session model waits ≈ 0.24 s): above that, per-step is cheaper.
- **With E1's real model waits:** per-step bills **4.8× less** (2.25 s vs 10.87 s) and is **1.0% slower**
  end to end (19.33 s vs 19.13 s). At 256 MB that is 0.56 vs 2.72 GB-s per agent run.
- **Per-step overhead** (per-step billed minus one-call's tool work, ≈ 0.24 s): workspace restore on every
  call adds ≈ 142 ms (190 ms of download + extract over 7 calls, minus the one restore of one-call) = **59%**;
  saving after the 2 workspace-changing steps ≈ 55 ms = **23%**; the remaining ≈ 18% is the cost of 6
  extra invocations (HTTP round trip and handler entry).

## Verdict
- **H1 right in shape, break-even slightly outside the range.** Per-step is flat (±2%, rule ±10%) and
  one-call grows by exactly the in-session waits. The break-even is s ≈ 0.15, below the predicted
  0.2–0.5: today the tool work took 2.0 s instead of the 3.5 s measured on 2026-11-18, so per-step's
  overhead is smaller in absolute terms (0.24 s vs 0.46 s) and per-step wins even earlier. The 11-18
  numbers were a single run of 3 repetitions on an unknown power state; we did not investigate further.
- **H2 right in direction and rule, ratio larger than predicted.** 4.8× instead of 2.5–3.5×, for the
  same reason (smaller tool work, so the billed model waits dominate one-call even more). End-to-end
  penalty 1.0% (predicted ≤ 5%). By the rule (≥ 2× cheaper, < 10% slower), the headline is
  **"one invocation per tool call, state in storage"**, and E4 checks whether cold starts cancel it.
- **H3 borderline.** Restore is 59% of the overhead (threshold ≥ 60%), saving 23% (threshold ≤ 25%).
  Restore is the main cost, as predicted, but invocation overhead (18%) is not negligible.
- **Method lesson:** laptop power state changes results by up to 1.8×; experiments must log it.

## Next
- **E4 on GCP:** the same sweep with real cold starts and cloud storage. The question: per-step makes up
  to 7 invocations per session instead of 1; how many of them are cold, and how much does each cost?
  Hypothesis to be written before running.
- Report figure: billed time vs model-wait scale, both modes (this table).
- Per-step overhead could shrink with `save = "changed"` and the per-container dependency cache (D5);
  measure only if E4 shows the overhead matters.

**Re-analysis (2026-12-10):** numbers with the team's shared metric (final model turn billed to one-call, break-even per turn) are in `2026-12-08_gcp-breakeven.md`, section "Re-analysis with the shared metric".
