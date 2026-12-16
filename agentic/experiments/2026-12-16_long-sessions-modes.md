# E11: one-call vs per-step on long sessions, two models and two harnesses (2026-12-16)

**Status:** planned. Hypotheses committed before any run.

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

## Results
(pending)
