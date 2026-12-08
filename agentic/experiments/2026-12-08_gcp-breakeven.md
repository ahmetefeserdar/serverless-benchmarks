# E5: where is the break-even on GCP? (2026-12-08)

**Status:** planned. Hypotheses and decision rules below were written before any run.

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
*(to be filled)*

## Verdict
*(to be filled)*

## Next
*(to be filled)*
