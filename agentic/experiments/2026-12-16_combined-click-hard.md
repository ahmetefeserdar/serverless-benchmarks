# E10: combined agent sessions on a large repository, web-fetch + code-exec on click hard (2026-12-16)

**Status:** recorded 2026-12-16 15:29–16:26 (9 sessions, all completed). Hypotheses committed before
any run (bdba634d), amendment before r06–r08 (354c1bd8). Replays: E11.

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
| run | model turns | tool calls | web-fetch | tests pass at end | code replay check | median per turn | model time | input tokens |
|---|---|---|---|---|---|---|---|---|
| r00 | 20 | 24 | 3 | yes | OK | 6.19 s | 178.8 s | 454k |
| r01 | 41 | 50 | 2 | yes | OK | 13.06 s | 783.6 s | 1.88M |
| r02 | 22 | 31 | 6 | yes | OK | 6.86 s | 191.8 s | 664k |
| r03 | 34 | 39 | 6 | yes | OK | 8.38 s | 342.5 s | 1.11M |
| r04 | 36 | 41 | 7 | yes | OK | 8.59 s | 406.1 s | 1.34M |
| r05 | 40 | 44 | 7 | yes | OK | 6.70 s | 555.0 s | 1.40M |
| r06 | 29 | 36 | 4 | yes | OK | 5.43 s | 287.4 s | 826k |
| r07 | 44 | 47 | 6 | yes | OK | 8.41 s | 505.1 s | 1.61M |
| r08 | 31 | 38 | 6 | yes | OK | 9.61 s | 352.1 s | 1.28M |

All turns pooled (297): median **7.96 s**, p5 1.69 s, p95 34.9 s. Tokens: 10.56M in, 0.28M out.
Web-fetch: 2–5 distinct pages per session, read further into with `start_index` 0–3 times.

Run log and deviations:
- The first attempts of r06 and r07 (16:12–16:15) failed on network errors on the laptop
  (`Temporary failure in name resolution`, a read timeout); no trace was written. Both were restarted at
  16:16–16:17 and completed. r06, r07 and r08 overlapped in time; E12/E12b sessions overlapped with
  r01, r05 and r06–r08. Their medians per turn (5.4–9.6 s) are inside the range of the sequential runs
  r00–r04 (6.2–13.1 s).
- All sessions used the same local `720.code-exec` container as the E12 sessions (SeBS reuses one
  container per benchmark); every session has its own workspace key and all code replay checks pass.
- Laptop on battery, not plugged in (D10/D11 ask for plugged in). Recording keeps only the tool
  sequence and the model latencies (measured against the remote API); the replays re-execute the
  tools and are run plugged in, so this does not enter the results.

## Verdict
- **H1 right.** 9 of 9 sessions fixed both bugs (588 passed) within 45 turns; all code replay checks
  match. Ahmet's minimal loop without web-fetch fixed 2 of 3.
- **H2 mostly right.** Tool calls 24–50 (r00 below 30), turns 20–44 (r00 below 25). Web-fetch 2–7 per
  session, above the predicted 1–3: unlike in E8, the model came back to the web during the session.
- **H3 half right.** Median per turn 7.96 s, at the top of 4–8 s; model time per session 179–784 s, above
  120–300 s in 6 of 9 sessions. Long sessions in a larger repository are where the waits get long, as
  E8 expected: 4.6× the median per turn of E8's tomli sessions.
- **Confounder.** Ahmet's click hard sessions with the same model on 12-08 had 5.2–7.5 s per turn. The
  higher values today may partly be load on the model's last day; this cannot be separated now.
- **H4:** see E11.
