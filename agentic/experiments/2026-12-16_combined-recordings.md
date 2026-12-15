# E8: combined agent sessions, web-fetch + code-exec (2026-12-16)

**Status:** planned. Hypotheses below were written before any run.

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
- 1 smoke run (2026-12-15), then 5 runs (2026-12-16 morning). Traces:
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
*(to be filled)*
