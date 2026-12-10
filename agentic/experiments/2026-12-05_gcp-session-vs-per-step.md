# E4: one-call vs per-step on GCP, with cold starts (2026-12-05)

**Status:** done (2026-12-05). Hypotheses and decision rules were committed before any run (7582e2d8); the memory amendment before run 2 (0da5b78a).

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
Raw outputs in the git-ignored `private/`; committed copy without addresses and project id:
`data/2026-12-05_gcp-session-vs-per-step/`. Laptop plugged in for every replay (logged).

### Run 1 (256 MB): stopped by out-of-memory
7 of 12 replays completed, then HTTP 503. Instances were killed for exceeding 256 MB (see the
amendment), so calls landed on new instances in the middle of sessions; the data is kept in
`run1-oom-256mb/` but not used.

### Run 2 (512 MB): reported
3 repetitions per cell, medians (range). Billed = sum of invocation wall times seen by the client.

| | billed | end-to-end | cold calls per session |
|---|---|---|---|
| one-call, forced cold | 21.28 s (19.83–22.42) | 29.53 s | 1, 1, 1 |
| one-call, warm | 19.00 s (18.03–22.00) | 27.25 s | 0, 0, 0 |
| per-step, forced cold | 19.32 s (13.81–29.84) | 36.40 s | 1, 1, 2 |
| per-step, "warm" | 17.50 s (16.80–17.70) | 34.58 s | 1, 1, 1 |

- **Billed ratio one-call / per-step: 1.09× warm, 1.10× cold.** Per-step is cheaper by about 9–10%,
  with a large spread in the cold cell.
- **Per-step was never fully warm.** Every per-step session had at least one call on a new instance:
  in "warm" runs it was the first call once and `apply_patch` (step 8) twice, although all calls were
  sequential and the previous run had warmed an instance. With one request per instance, the platform
  sometimes routes the next call to a newly started instance instead of the idle one.
- **A call on a new instance pays twice:** ~2–3 s of instance start (client wall minus function time),
  plus rebuilding the per-instance dependency cache in `/tmp` (`deps_restore`: 3.1–3.7 s; `apply_patch`
  took 4.2 s in the function instead of 0.3 s). This is the ephemeral state from D5 being lost.
- **Tool work:** one-call's function time (model waits excluded) median 9.9 s warm; per-step's summed
  function time 13.7 s warm. The 3.9 s difference is mostly that cache rebuild.
- **End to end, per-step is 7.3 s slower warm (+27%) and 6.9 s slower cold (+23%).**
- **Forced cold start:** +2.3 s billed for one-call (21.28 vs 19.00 s).
- **Billing (checked 2026-12-08, last 30 days, whole project incl. E4a):** Cloud Run usage $0.01, offset by
  "other savings" of −$0.01 (free allowance and/or promotional credits): net total $0.000001. Cloud Build and Cloud Storage do not
  appear (within their free allowances). The dollar amount is too small to compare modes, so cost is
  reported as billed time (GB-s).
- Calibration from the adapter check (per-step overhead 3.1 s) was a single run at 256 MB, which was
  already out of memory once; it underestimated the overhead.

## Verdict
- **H1 wrong.** Predicted per-step 1.2–1.8× cheaper (~1.4×); measured **1.09–1.10×**. Per-step's overhead
  on GCP is ~7.3 s per session (vs 0.24 s locally), which nearly cancels the 8.8 s of model waits it avoids
  billing. Causes: slower cloud CPU, calls on new instances that rebuild the dependency cache, and client
  round trips per call.
- **H2 right on the count, wrong on the mechanism.** At most 2 cold calls per per-step session (1, 1, 1,
  1, 1, 2), but not because sequential calls reuse the warm instance: one cold call appeared even in
  "warm" sessions, often in the middle. The count stays low; its cost is higher than predicted because
  each one also loses the ephemeral state.
- **H3 wrong.** Predicted 2–5 s (7–18%) slower end to end; measured 6.9–7.3 s (23–27%).
- **Rule outcome:** ratio < 1.2× → the recommendation becomes conditional. Per-step pays off only when the
  model waits inside a session exceed per-step's overhead: on this platform and session, **break-even ≈
  7.3 s of in-session model waits** (locally 0.24 s, E3). With E1's model (~4 s per turn) that is roughly
  two model turns between tool calls. Tool-heavy sessions with few model turns should stay in one
  invocation; long, model-bound sessions should be split, and their ephemeral state should be cheap to
  rebuild or kept outside `/tmp`.

## Next
- Report: E3 (mechanism, local) + E4 (real platform) as the core result: "the break-even model wait
  depends on the platform's per-invocation overhead, which ephemeral state dominates".
- Possible follow-ups, only if time allows: per-step with the dependency cache in the workspace snapshot
  (`state = "full"`, D5) to avoid the rebuild; more repetitions for the high-variance cold cell; a
  longer session (more model turns) to show the regime where per-step clearly wins.
- The extra failing test on GCP (known problem above) is still open.

**Re-analysis (2026-12-10):** numbers with the team's shared metric (final model turn billed to one-call, break-even per turn) are in `2026-12-08_gcp-breakeven.md`, section "Re-analysis with the shared metric".
