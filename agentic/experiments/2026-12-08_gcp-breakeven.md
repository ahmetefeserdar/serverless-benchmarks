# E5: where is the break-even on GCP? (2026-12-08)

**Status:** done (2026-12-08). Hypotheses and decision rules were committed before any run (458e60b8).

## Question
E4 measured one point (E1's real model waits, 8.83 s inside the session) and *calculated* the
break-even between one-call and per-step at ~7.3 s of in-session model waits. E5 sweeps the model
waits on GCP and measures where the two billed-time lines actually cross; it is E3's sweep on the
real platform.

## Setup
| | |
|---|---|
| platform | GCP Cloud Functions gen2, `europe-west1`, 1 vCPU, 512 MB, one request per instance (D11, D13) |
| benchmark / trace | `720.code-exec` size `large`, `traces/code-fix-add.e1-waits.json` (as E4) |
| model-wait axis | `--latency-scale s` ∈ {0, 0.5, 1, 1.5} → in-session waits 0 / 4.4 / 8.8 / 13.2 s (total waits 0 / 8.5 / 17.1 / 25.6 s) |
| modes | one-call, per-step; alternating per repetition, the starting mode alternates too (D10) |
| repetitions | 3 per point and mode (24 replays, ~12 min) |
| cold starts | not forced; one deploy at the start, then the platform decides. `is_cold` is recorded per call |
| billed time | sum of invocation wall times seen by the client (`tool_s`), as in E3/E4 |
| client | laptop, plugged in, state logged |

Script: `2026-12-08_gcp-breakeven.py`. Raw outputs in the git-ignored `private/`; committed copy via
`agentic/redact.py`; the function is deleted after the run (D12).

## Hypotheses (written before running)
Model from E4 run 2 (warm medians): one-call billed = 19.00 s − 8.83 s + W = **10.2 s + W**, where W is
the in-session model wait; per-step billed ≈ **17.5 s**, independent of W.

| s | 0 | 0.5 | 1 | 1.5 |
|---|---|---|---|---|
| in-session waits W | 0 s | 4.4 s | 8.8 s | 13.2 s |
| one-call billed (pred.) | 10.2 s | 14.6 s | 19.0 s | 23.4 s |
| per-step billed (pred.) | 17.5 s | 17.5 s | 17.5 s | 17.5 s |
| cheaper (pred.) | one-call 1.7× | one-call 1.2× | per-step 1.09× | per-step 1.34× |

- **H1 (one-call is linear in the waits).** A line through the one-call medians has slope 0.95–1.05 s
  billed per second of in-session wait and intercept 9–12 s.
- **H2 (per-step is flat).** Per-step medians stay within ±15% of their mean across all s (wider than E3's
  ±2% because calls on new instances add 5–7 s at random, E4).
- **H3 (break-even).** The two fitted lines cross at **W between 5 and 10 s** (predicted 7.3 s), i.e.
  between s = 0.5 and s = 1.

*Rule:* if the measured break-even is within 5–10 s, the report states "~7 s of in-session model waits
on GCP vs 0.24 s locally" with the E3 and E5 curves side by side. If it is outside, the report uses the
measured value and we recheck E4's overhead breakdown (cold calls, cache rebuild, round trips) before
the talk.

## Results
Ran 2026-12-08 evening, laptop plugged in (logged), one deploy, no forced cold starts. Raw outputs in the
git-ignored `private/`; committed copy: `data/2026-12-08_gcp-breakeven/`. Function deleted afterwards.

| s | in-session waits W | one-call billed | per-step billed | cheaper | end-to-end one-call / per-step |
|---|---|---|---|---|---|
| 0 | 0 s | 11.09 s (10.60–15.24) | 13.14 s (13.04–16.31) | one-call 1.18× | 11.09 / 13.14 s (+18%) |
| 0.5 | 4.4 s | 14.91 s (14.60–15.71) | 12.77 s (12.49–13.03) | per-step 1.17× | 19.03 / 21.32 s (+12%) |
| 1 | 8.8 s | 19.78 s (19.75–20.19) | 12.77 s (12.70–12.94) | per-step 1.55× | 28.03 / 29.85 s (+6%) |
| 1.5 | 13.2 s | 24.53 s (24.04–24.73) | 12.74 s (12.26–13.47) | per-step 1.93× | 36.90 / 38.36 s (+4%) |

Medians of 3 (range). Fitted lines over the medians:
- one-call billed = **1.024 × W + 10.80 s**
- per-step billed = **−0.027 × W + 13.03 s**
- **break-even W = 2.1 s** of in-session model waits.

**Cold calls:** 1 of 84 per-step calls and 1 of 12 one-call calls, both in the very first replays after the
deploy. Dependency-cache rebuilds (`deps_restore`): one, 2.0 s, in the first per-step replay. In E4, every
per-step session had at least one call on a new instance.

## Verdict
- **H1 right.** One-call slope 1.024 (rule 0.95–1.05), intercept 10.8 s (rule 9–12 s).
- **H2 right.** Per-step medians 12.74–13.14 s, within ±2% of their mean (rule ±15%).
- **H3 wrong.** Break-even at **2.1 s**, not 5–10 s (predicted 7.3 s). Per-step was much cheaper than in
  E4: 12.8 s instead of 17.5 s, because here its calls almost never landed on a new instance.
- **Recheck of E4 (as the rule requires):** E4 forced cold starts by updating the function configuration
  before half of the replays. Each update rolls out a new revision, and the replays right after it kept
  meeting new instances, including in the "warm" runs. E5 deployed once and never changed the configuration,
  so the platform reused instances: per-step paid its overhead (≈ 2.0 s per session: round trips,
  workspace restore and save) but almost no cache rebuilds. E4's 7.3 s is therefore the break-even **while
  instances churn** (after deployments, scale-outs, idle evictions); E5's 2.1 s is the break-even on a
  **stable deployment**.
- **Rule outcome:** report the measured value. The talk and report state two regimes on GCP: ~2 s of
  in-session model waits with warm, reused instances; ~7 s when sessions meet new instances. Locally
  (E3) it is 0.24 s. With E1's model (~4 s per turn), one model turn inside a session is already enough
  for per-step to bill less on a stable deployment.
- **Method lesson:** forcing cold starts through configuration updates disturbs the calls that follow;
  cold-start experiments should keep their "warm" controls on an untouched revision.

## Next
- Talk/report figure: billed time vs in-session model waits, E3 (local) and E5 (GCP), with E4's churn
  point marked.
- E6 (optional): keep the dependency cache in the workspace snapshot (`state = "full"`), which matters
  only in the churn regime.

## Re-analysis with the shared metric (2026-12-10)
The team agreed on 2026-12-09 that one-call is billed for every model wait **from the first tool call
until the final answer** (the agent does not know which tool call is its last), and that break-even is
given **per model turn**. E3–E5 had billed one-call only for the waits between tool calls, not for the
final turn. `2026-12-10_reanalysis_shared_metric.py` adds the final turn to one-call (one-call's billed
time grows 1.02 s per second of wait, E5 H1); per-step is unchanged. Output:
`data/2026-12-10_reanalysis/output.txt`. The verdicts above stay as they were; these are the numbers to
use in the talk and report.

| | per-step cheaper at E1's real waits | break-even per model turn (3 turns in the span) |
|---|---|---|
| local, warm (E3) | 4.8× → **7.6×** | **0.07 s** |
| GCP, stable deployment (E5) | 1.55× → **2.04×** | **0.72 s** |
| GCP, instance churn (E4) | 1.09× → **1.44×** | **2.44 s** |

Ahmet's 17 recorded sessions (`2026-12-08_code-exec-recordings-and-modes.md`, same definitions): at most
0.28 s per turn locally and 0.17–0.61 s on GCP. Our synthetic session is more tool-heavy (7 tool calls
for 3 turns), so its GCP break-even per turn is somewhat higher. Real Muse turns take 1–7 s, above every
break-even except possibly the churn regime with fast turns.

**Cross-check with the shared script (2026-12-11).** Ahmet's `agentic/compare_invocation_modes.py`
(team definitions) on `traces/code-fix-add.e1-waits.json`, locally, scale 1: session 17.04 s, step
2.13 s billed, break-even 0.05 s per turn (3 counted turns), no-reuse 5.22 s. Our re-analysis of E3:
17.10 s, 2.25 s, 0.07 s per turn. The two pipelines agree within 6%. Output:
`data/2026-12-10_reanalysis/xcheck-shared-script-local.json`. Both measure billed time on the client,
including the network round trip of each call (~50 ms from our laptop, ~80 ms from Ahmet's).
