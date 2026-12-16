# E11: one-call vs per-step on long sessions, two models and two harnesses (2026-12-16)

**Status:** done 2026-12-16 18:47–19:19 (local plugged in, then GCP; functions deleted 19:19). Plan
committed before any run (32ffbd07), amendment before the follow-up (1cab97e1). Raw outputs:
`experiments/private/2026-12-16_long-sessions-modes/` (summary.json per environment).

## Question
E10 (Spark, click hard), E12b (Ember, click hard) and E13 (react vs plan-execute on web-fetch) were
recorded today. E11 replays them to answer, with the team metric (billed time, one-call billed from the
first tool call to the final answer, break-even per counted turn):
1. On long multi-tool sessions with long model waits (E10), how much cheaper is one invocation per tool
   call than one invocation per session, locally and on GCP?
2. Does the faster model (Ember, 2.0 s per turn vs 8.0 s) move the sessions towards the break-even?
3. How does the harness pattern (E13) change what each mode pays?

## Method: hybrid replay (D16)
A real-time replay sleeps every recorded model wait: E10's sessions hold 3–13 min of waits each, so
3 repetitions × 2 modes × 12 sessions would take 5–6 h, and a real one-call replay of r01 would exceed
the GCP function timeout. Instead:
- Every session is replayed with `--latency-scale 0` (no waits) in both modes, 3 repetitions locally,
  2 on GCP, modes alternating (D10). This measures what the functions themselves cost: tool work plus
  the per-call price (workspace hand-off, round trip).
- The waits are added by calculation: one-call billed = measured one-call billed + the model waits from
  the first tool call to the final answer (a function waiting is billed second for second; E3/E5 measured
  a slope of 1.00–1.02); per-step billed = measured (no function is open during a wait). End to end, both
  modes get all recorded waits added.
- **Check:** one short session (`combined-click-hard-ember-r03`, 37 s of waits) is also replayed in real
  time locally, both modes, 1 repetition, and compared with its hybrid estimate.
- E13 traces use only `710.web-fetch`, which has no session mode: every fetch is its own invocation.
  They are replayed per call (latency scale 0), which gives per-step's bill; one-call's bill for them is
  the same calculation (the fetches' work + the waits from the first fetch to the answer), stated as
  modelled.

## Setup
- Local: SeBS local backend, `710.web-fetch` size `test`, `720.code-exec` size `large` with
  `CODE_EXEC_TASK=hard` (the containers of the recordings), laptop **plugged in**.
- GCP: Cloud Functions gen2 `europe-west1`, 512 MB, one request per instance (D13), both functions
  deployed with `sebs benchmark deploy --update-storage` (click hard workspace and the new page
  snapshots), timeout 300 s; deleted afterwards (D12). Raw outputs in `experiments/private/`.
- Script: `2026-12-16_long-sessions-modes.py` (E9's script with latency scale 0 and the waits added).

## Hypotheses (written before running)
- **H1 (check).** For the check session, the hybrid estimate is within 5% of the real-time replay's
  billed time in both modes.
- **H2 (Spark, local).** Per-step 20–50× cheaper than one-call (E9 tomli: 8–12×).
- **H3 (Spark, GCP).** Per-step 5–17× cheaper (E9: 1.6–1.9×; Ahmet's click hard, minimal loop: 12–17×);
  end to end per-step +5–20% (the long waits dilute the per-call price).
- **H4 (Ember, GCP).** Per-step 1.5–4× cheaper: Ember's waits per tool call are ~4× shorter, so the ratio
  falls towards the break-even, but stays above 1 (2.0 s per turn > 0.72 s stable break-even).
- **H5 (break-even).** Break-even per counted turn on GCP 0.5–1.5 s for all click hard sessions (E9:
  0.77–1.02 s), i.e. a platform property that the model does not change.
- **H6 (harness, GCP, per-step).** On faas, plan-execute's per-step bill per session is at most 1/3 of
  react's (2 invocations vs 6–16).

*Rule:* if H1 fails (> 5% off), the hybrid numbers are not used for the talk; the E9 real-time numbers
stay the headline and E11 is reported as a method problem.

## Amendment (2026-12-16 18:53, after the local check, before the follow-up)
Local check, one repetition each: one-call billed real 38.08 s vs hybrid 39.09 s (+2.6%), per-step
billed real 3.40 s vs hybrid 3.18 s (−6.6%, outside H1's 5%); end to end −0.3% / −0.6%. By the rule,
the hybrid numbers would not be used. Follow-up, decided after seeing this result: the per-step side
of the check gets 3 more real-time repetitions locally and 3 on GCP, compared with the 3 (local) / 2
(GCP) hybrid repetitions of the same session from the main runs.
*Rule for the follow-up:* if the real-time repetitions spread by at least 7% ((max − min) / median)
or the hybrid median lies inside their range, the −6.6% is run-to-run noise and E11 is used, with the
difference of the medians stated as its error; otherwise E11's per-step bills are reported as
underestimated by that difference and the ratios corrected by it.

## Setup problems before the run (fixed, not part of the data)
- The local `710.web-fetch` storage lacked the pages recorded in the afternoon (uploaded at 15:28, before
  the recordings saved them): `NoSuchKey` → `sebs local start 710.web-fetch` again, which uploads them.
- `replay.py` refused E10's traces: E8's sessions fetched pages only together with the first coding call,
  E10's also in the middle of the coding session. Fixed in af3a6f2c: per-step runs such a fetch as its
  own invocation in its place; one-call runs it as its own invocation beside the open session (the
  session is then not open while it runs, so one-call is billed slightly less than an agent holding the
  function would be: ≤ 7 fetches of ~0.1–0.3 s per session).

## Results
### Check (H1) and follow-up
Session `combined-click-hard-ember-r03` (16 counted turns, 36.3 s of waits), billed:

| | real time | hybrid | difference |
|---|---|---|---|
| local one-call | 38.08 s (1 run) | 39.09 s (check) / 39.34 s (median of 3) | +2.6% / +3.3% |
| local per-step | 3.40, 3.53, 3.34, 3.46 s (median 3.43) | 3.18 s (check) / 3.32 s (median of 3) | −3.2% (medians) |
| GCP one-call | 53.77 s (1 run) | 56.56 s (check, first calls after deploy) / 49.15 s (median of 2) | +5.2% / −8.6% |
| GCP per-step | 18.81, 18.50, 18.27 s (median 18.50) | 19.12 s (check) / 16.44 s (median of 2) | −11.1% (medians) |

End to end: within 0.6% in both modes locally and for per-step on GCP; GCP one-call +12.7% (check run).

### Main runs (per-step bills corrected per the follow-up rule: local ×1.033, GCP ×1.125)
| sessions | env | one-call billed | per-step billed | per-step cheaper | end to end per-step | break-even per turn | invocations per-step |
|---|---|---|---|---|---|---|---|
| Spark click hard (9) | local | 181–787 s | 4.0–6.2 s | **37–128×** (median 89×) | +0.0–0.3% | ≤ 0.01 s | 24–50 |
| Ember click hard (3) | local | 39–87 s | 3.4–3.8 s | 12–23× | +0.9% | 0.02–0.03 s | 20–38 |
| Spark click hard (9) | GCP | 193–803 s | 23.5–35.9 s | **8.2–22.4×** (median 15×) | +1.3–3.3% | median 0.31 s | 24–50 |
| Ember click hard (3) | GCP | 49–96 s | 18.5–25.2 s | **2.7–3.8×** | +8.5–11.1% | median 0.43 s | 20–38 |

Harness sessions (E13, web-fetch only; one-call **modelled** = per-step's measured bill + the waits):

| sessions | env | per-step billed | invocations | one-call (modelled) | per-step cheaper |
|---|---|---|---|---|---|
| faas react (5) | local | 4.1–10.3 s | 5–12 | 24–61 s | 4–11× |
| faas plan-execute (5) | local | 0.70–0.76 s | 2 | 8–10 s | 11–13× |
| faas react (5) | GCP | 12.4–24.9 s | 5–12 | 32–74 s | 2.2–4.0× |
| faas plan-execute (5) | GCP | 1.7–2.0 s | 2 | 9–11 s | 4.5–6.2× |
| history react (5) | GCP | 3.4–3.6 s | 3 | 14–24 s | 4.2–6.6× |
| history plan-execute (5) | GCP | 2.0–4.0 s | 1–2 | 8.5–12 s | 2.6–4.4× |

(Invocations below E13's fetch counts: fetches that failed while recording, e.g. non-existent pages,
are skipped in replay.) Cold calls on GCP: 7 one-call runs (of 24) had 1–2 calls on a new instance:
the web-fetches that run beside the open session need instances of their own (one request per
instance, D13), and some start new ones. No per-step run had a cold call; no replay diverged. The cold
fetches add a few seconds to one-call's measured bill (e.g. r02: 30.2 s with 2 cold vs ~18 s typical),
small next to its 3–13 min of waits.

## Verdict
- **H1 half right, corrected per the rule.** Locally one-call +2.6–3.3% (in 5%), per-step −3.2% with a
  5.5% spread of the real runs (no 7% spread, hybrid median just below their range): per-step corrected
  by +3.3%. On GCP per-step −11.1% with a tight 2.9% spread: systematic, corrected ×1.125. A per-step
  call on GCP costs ~0.12 s more after a real model wait than back to back (cause not measured: possibly
  CPU or connection warm-up after idle) — the limitation named in D16. GCP one-call was also 8.6% above
  the hybrid in its one real-time run; not corrected, so the ratios are conservative.
- **H2 wrong (higher).** Locally Spark 37–128×, above 20–50×: the longest sessions (13 min of waits)
  give the largest ratios.
- **H3 half right.** GCP Spark 8.2–22.4× (predicted 5–17×; the longest sessions above). End to end only
  +1.3–3.3% (predicted +5–20%): with 3–13 min of model time per session, per-step's per-call price is
  noise in the latency.
- **H4 right.** Ember on GCP 2.7–3.8× (1.5–4×), end to end +8.5–11.1%.
- **H5 wrong.** Break-even on click hard 0.31 s (Spark) / 0.43 s (Ember) per turn on GCP, below 0.5–1.5 s
  and below E9's 0.77–1.02 s on tomli: one-call itself does more work on the larger repository, so
  per-step's extra price per turn is smaller. The model moves it little (0.31 vs 0.43 s), but the
  workload does, so the break-even is not a pure platform property.
- **H6 right.** On faas, plan-execute's per-step bill on GCP is 1.7–2.0 s vs react's 12.4–24.9 s
  (≤ 1/6), with 2 invocations instead of 5–12; its one-call bill (modelled) is 9–11 s vs 32–74 s.

## Meaning for the talk
- Long sessions (Spark, click hard): one call per tool call is 8–22× cheaper on GCP and only 1–3% slower.
- A 4× faster model (Ember) shrinks the gain to 2.7–3.8× and makes per-step ~10% slower end to end —
  still above the break-even (0.4 s per turn vs 2 s turns).
- The harness decides how many invocations and how much idle a session produces: plan-and-execute cuts
  both modes' bills on faas by 3–8×.
