# E10: combined agent sessions on a large repository, web-fetch + code-exec on click hard (2026-12-16)

**Status:** planned. Hypotheses committed before any run.

## Question
E8's combined sessions (tomli) were short: 9–12 model turns, 1.7 s per turn, because the repository is
small and the contexts stay short. E8's verdict names long sessions in larger repositories as the place
where model waits get long. E10 records combined sessions on the larger repository with two planted
bugs (`click hard`), before `muse-spark-1.3-contributor` is retired (2026-12-16 17:00 CET), so that
E11 can compare the invocation modes on a long multi-tool workload. It also gives a second data point
for Copik's core question (cost of one invocation per tool call vs one per session) with longer waits.

## Setup
- Recorder: `agentic/record.py --code-exec out_720.code-exec.json --max-turns 45` (minimal loop, same
  code as E8, commit f19c066c; run through `muse-run record`).
- Functions: `710.web-fetch` size `test` and `720.code-exec` size `large` with `CODE_EXEC_TASK=hard`
  (click 8.1.7, two planted bugs: `<=` → `<` in the help layout in `formatting.py` and a swapped
  max-bound comparison in `types.py`; 15 tests fail at start; `test_fast_edit` deselected). SeBS local
  backend, laptop plugged in.
- Task (Ahmet's click prompt plus E8's look-up sentence): "The test suite of the repository
  click-8.1.7 fails. First read the Wikipedia article on command-line interfaces
  (https://en.wikipedia.org/wiki/Command-line_interface) to understand the domain, then find the bug
  and fix it." The agent is not told how many bugs there are.
- 1 smoke run (`r00`), then up to 5 runs, sequentially, until the 17:00 cutoff. Traces:
  `agentic/traces/combined-click-hard-rNN.json`.
- Comparisons: vs E8 (same recorder and model, small repository) and vs Ahmet's click hard sessions
  with the minimal loop and only coding tools (`2026-12-08_code-exec-recordings-and-modes.md`:
  2/3 fixed, 28–40 turns, 37–45 tool calls, 5.2–7.5 s per turn).

## Hypotheses (written before running)
- **H1 (the task works).** At least 3 of 5 sessions end with all tests passing within 45 turns; the
  code replay check matches the recording for every session.
- **H2 (shape).** 25–45 model turns and 30–55 tool calls per session, of which 1–3 are web-fetch calls.
- **H3 (latency).** Median model latency per turn 4–8 s (Ahmet's click hard minimal loop: 5.2–7.5 s),
  so 3–4× E8's 1.72 s; model time per session 120–300 s.
- **H4 (E11 prediction, replay, no model needed).** One-call vs per-step on these sessions: locally
  per-step 20–50× cheaper (E9 tomli: 8–12×), on GCP 5–17× (E9: 1.6–1.9×; Ahmet's click hard: 12–17×);
  break-even per model turn stays below 1.5 s, far under the real waits.

*Rule:* if fewer than 3 sessions succeed, E11 uses only the successful ones and the talk mentions the
failure rate. If the model is switched off before 5 runs, the completed runs are kept and the count is
stated.

## Amendment (2026-12-16 16:10, before r06–r08)
Three more Spark sessions (r06–r08) were added after r00–r04 and E12b (Ember, 2.0 s per turn vs Spark
8.5 s) had been seen. Reason: Spark's median per turn is above Ahmet's on the same task on 12-08
(5.2–7.5 s), possibly from load on the model's last day; more Spark samples are only possible before
17:00. No new hypotheses; H1–H4 are judged on all runs, and the decision to add runs is stated.
To finish before the cutoff, r06 and r07 run at the same time (r05 may still be running); start
times are logged, so overlapping and non-overlapping sessions can be compared.

## Results
(pending)
