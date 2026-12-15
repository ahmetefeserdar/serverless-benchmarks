# E1b: more web-fetch tasks with Muse (2026-12-15)

**Status:** planned. Hypotheses below were written before any run.

## Question
E1 recorded 20 runs of one task. Do model latency and run-to-run variation look the same on other
tasks? Last chance to record with `muse-spark-1.3-contributor` (retired 2026-12-16 17:00 CET).

## Setup
As E1 (`2026-12-02_muse-latency.md`): minimal loop `agentic/record.py`, `710.web-fetch` size `test`,
SeBS local backend, laptop plugged in. Two new tasks, 5 runs each:
- `faas`: "What is function as a service, and which cloud providers offer it? Use Wikipedia."
- `history`: "Summarise the history of cloud computing in three sentences. Use Wikipedia."
Traces: `agentic/traces/muse-webfetch-faas-rNN.json`, `muse-webfetch-history-rNN.json`.

## Hypotheses (written before running)
- **H1.** Median model latency per turn 3–5 s (E1: 4.0 s), first turn ~2 s.
- **H2.** Latency grows with the turn number, as in E1 (context grows).
- **H3.** Runs of the same task differ in turns and tool calls (E1: 2–6 turns, 2–7 calls).
*Rule:* if the per-turn median is outside 3–5 s, the talk states the latency as task-dependent and
gives the range over the three tasks instead of E1's single number.

## Results
*(to be filled)*
