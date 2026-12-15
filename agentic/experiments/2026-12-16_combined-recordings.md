# E8: combined agent sessions, web-fetch + code-exec (2026-12-16)

**Status:** done (recorded 2026-12-15 late evening, before the cutoff). Hypotheses were committed before any run (f19c066c).

## Question
So far every trace used one tool family. Real coding agents also look things up. E8 records sessions
that use `710.web-fetch` and `720.code-exec` together, before `muse-spark-1.3-contributor` is retired
(2026-12-16 17:00 CET), so that the invocation modes can be compared on a multi-tool workload.

## Setup
- Recorder: `agentic/record.py --code-exec <out_720.json>` (minimal loop; coding tools and workspace
  hand-off from `agentic/record_code_exec.py`; code steps checked by a one-call replay afterwards).
- Functions: `710.web-fetch` size `test` and `720.code-exec` size `test` (tomli-2.0.1 with the planted
  bug: the TOML boolean `true` is parsed as False), SeBS local backend, laptop plugged in.
- Task: "The test suite of the repository tomli-2.0.1 fails. First read the Wikipedia article on TOML
  (https://en.wikipedia.org/wiki/TOML) to understand the format, then find the bug and fix it."
- 1 smoke run (`r00`), then 5 runs, all on 2026-12-15 (moved forward from the planned morning of 2026-12-16 because the recorder worked at the first try). Traces:
  `agentic/traces/combined-tomli-rNN.json`.

## Hypotheses (written before running)
- **H1 (the task works).** At least 4 of 5 sessions read the TOML page and end with all tests passing;
  the code replay check matches the recording.
- **H2 (shape).** 8–20 model turns and 8–25 tool calls per session, of which 1–5 are web-fetch calls
  (10–30% of the calls).
- **H3 (latency).** Median model latency per turn 2–6 s (E1/E1b: 2.7–5.6 s per task).
*Rule:* if fewer than 4 sessions succeed, the replay comparison (E9) uses only the successful ones and
the talk mentions the failure rate.

## Results
| run | model turns | tool calls | web-fetch | tests pass at end | code replay check | model time |
|---|---|---|---|---|---|---|
| r01 | 9 | 12 | 1 | yes | OK | 23.1 s |
| r02 | 9 | 12 | 1 | yes | OK | 18.2 s |
| r03 | 10 | 11 | 1 | yes | OK | 20.1 s |
| r04 | 12 | 17 | 1 | yes | OK | 28.6 s |
| r05 | 11 | 15 | 1 | yes | OK | 24.8 s |

Smoke run `r00`: 10 turns, 11 tool calls, fixed, replay OK. Every session read the `TOML` page once,
in the first turn and in parallel with the first coding call, then worked only on the repository.
Model latency per turn: median **1.72 s**, p95 6.88 s. Web-fetch share of tool calls: 7.5%.

## Verdict
- **H1 right.** 5 of 5 sessions read the page, fixed the bug, and their code steps replay identically.
- **H2 half right.** Turns (9–12) and tool calls (11–17) in range, 1 web-fetch per session, but its
  share is 6–9% of the calls, below the predicted 10–30%: the model reads the page once and never
  returns to it.
- **H3 wrong.** Median 1.72 s per turn, below 2–6 s. The tomli repository is small and the contexts
  stay short; Ahmet's tomli sessions show the same (1.7–1.8 s, `2026-12-08_code-exec-recordings-and-modes.md`).
  Long sessions in larger repositories are where the waits get long (E1b `faas`, Ahmet's hard task).
- **Rule:** all 5 succeeded; E9 (replay of these sessions in the invocation modes) uses all of them.

## Next
- E9: replay the combined sessions with the shared script / replayer: one-call vs per-step, locally
  and on GCP. Two functions are involved: web-fetch has no state, code-exec hands its workspace over.
