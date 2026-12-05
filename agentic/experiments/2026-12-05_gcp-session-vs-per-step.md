# E4: one-call vs per-step on GCP, with cold starts (2026-12-05)

**Status:** planned. Hypotheses and decision rules below were written before any run.

## Question
E3 (local, warm) found per-step 4.8× cheaper than one-call with real model waits. On a real platform:
1. Does the advantage survive slower cloud CPUs, cloud storage and network calls?
2. How many cold starts does per-step pay per session (it makes 7 invocations instead of 1), and do they cancel the advantage?

## Setup
| | |
|---|---|
| platform | GCP Cloud Functions gen2, `europe-west1` (D11), 1 vCPU, 512 MB (run 2; 256 MB in run 1, see amendment) |
| concurrency | one request per instance (`gcp-concurrency: 1`, like AWS Lambda), so parallel calls need separate instances |
| benchmark | `720.code-exec`, size `large`, workspace state in Cloud Storage |
| trace | `traces/code-fix-add.e1-waits.json`: Ahmet's code-fix session with E1's real model waits (8.83 s inside the session, 17.08 s in total) |
| driver | `replay.py` from the laptop over HTTPS (endpoints from `sebs benchmark deploy`, D12 address hygiene) |
| cold | before a cold repetition, `sebs benchmark deploy --enforce-cold-start` changes the configuration, so the next call starts a new instance |
| order per repetition | cold one-call → warm per-step → cold per-step → warm one-call (each mode gets one cold and one warm run; every warm run follows a call that warmed the instance) |
| repetitions | 3 (12 replays, 6 forced cold starts, ~20 min) |
| billed time | as in E3: sum of invocation wall times seen by the client (`tool_s`). Cloud Run rounds billed time per request (granularity not verified), which adds a little per call for per-step |

Script: `2026-12-05_gcp-session-vs-per-step.py`. Raw outputs in the git-ignored `private/`; committed copy via `agentic/redact.py`. The function is deleted after the run.

### Calibration from the adapter check (2026-12-05, 1 run per mode, model waits scaled to 0)
- one-call (warm): 11.0 s for the whole session; per-step: 16.6 s summed, of which the first call was cold (7.15 s wall vs 4.65 s in the function, so ~2.5 s of cold start).
- Tool work on GCP is ~5× slower than on the laptop: `run_tests` 3.0–4.1 s vs 0.77 s.
- Per-step overhead (warm, model waits excluded) ≈ 14.1 − 11.0 ≈ **3.1 s**: workspace download + extract ~0.1 s per call, saves ~0.2–0.4 s, client round trips, and `run_tests` ~1 s slower per call than inside one-call.
- The 2 parallel calls (`grep`, `read_file`) did not report a cold start, although with concurrency 1 they need two instances.

### Known problem
On GCP `run_tests` reports one more failing test than recorded (2 failed instead of 1 before the patch, 1 instead of 0 after it, out of ~611); locally the recording matches. Same tests run, so the timing is comparable, but replays are marked `diverged`. Cause not investigated yet (likely an environment-dependent test).

## Amendment before run 2 (2026-12-05, hypotheses unchanged)
Run 1 (256 MB) stopped in its second repetition with HTTP 503. Cloud Logging: `Memory limit of 256 MiB
exceeded with 261 MiB used` (also once during the adapter check). On Cloud Run `/tmp` is held in memory,
so the extracted workspace and dependencies (~46 MB) plus pytest exceed 256 MB; each kill also moves the
next call to a new instance, which is why "warm" runs showed cold calls. Run 2 uses **512 MB** for both
modes (same for both, so the comparison is unaffected; billed GB-s double for both). Run 1's outputs are
kept in `private/.../run1-oom-256mb/` and summarised in the results.

## Hypotheses (written before running)
Model: one-call billed ≈ tool work (~11 s) + in-session waits (8.83 s) [+ cold start]; per-step billed ≈ tool work + 3.1 s overhead [+ cold start], independent of the waits.

**H1 (advantage shrinks but survives).** Warm, per-step bills **1.2–1.8× less** than one-call (predicted ~19.8 s vs ~14.1 s ≈ 1.4×), far below E3's 4.8×, because cloud tool work is ~5× slower while the model waits are the same.

**H2 (cold starts do not multiply).** Per-step sessions show **at most 2 cold starts** (the first call, plus possibly one for the parallel pair), not 7: sequential calls reuse the instance the previous call started. A forced cold start adds 1.5–4 s to the first call in both modes, so it does not change the ranking.

**H3 (latency price).** Per-step's end-to-end time is **2–5 s longer** than one-call's (≈ the 3.1 s overhead), i.e. 7–18% on a ~28–30 s run, above E3's 1%.

*Rule:* if per-step bills ≥ 1.2× less than one-call both warm and cold, the headline stays ("one invocation per tool call"), with the latency price from H3 stated next to it. If the ratio is below 1.2× or per-step is more expensive, the report recommends one-call for compute-heavy tools on slow instances and per-step only when model waits dominate, and we compute the break-even wait from these numbers.

## Results
*(to be filled)*

## Verdict
*(to be filled)*

## Next
*(to be filled)*
