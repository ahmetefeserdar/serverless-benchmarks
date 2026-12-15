# E1b: more web-fetch tasks with Muse (2026-12-15)

**Status:** done (2026-12-15). Hypotheses were committed before any run (b4069725).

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
Recorded 2026-12-15 evening, laptop plugged in, 10 runs, all completed.

| task | runs | model turns / run | tool calls / run | turn latency median (p5–p95) | first turn | tokens in / out |
|---|---|---|---|---|---|---|
| `faas` | 5 | 5–9 | 8–20 | **5.59 s** (1.78–11.08) | 1.92 s | 282,500 / 23,369 |
| `history` | 5 | 2–4 | 1–3 | **2.74 s** (1.56–11.93) | 2.15 s | 51,902 / 7,914 |
| E1 (`001`) | 20 | 2–6 | 2–7 | 4.00 s (1.73–8.08) | 2.02 s | 367,455 / 43,256 |

Median latency by turn number (runs reaching that turn):
- `faas`: 1.9, 4.5, 5.4, 4.9, 7.9, 7.4, 9.5, 9.1, 10.8 s (turns 1–9)
- `history`: 2.1, 2.5, 3.1, 8.4 s (turns 1–4)

Cost of the 10 runs: ~334k input and ~31k output tokens, about $0.04.

## Verdict
- **H1 wrong.** The per-turn median depends on the task: 5.6 s for `faas` (long, many fetches), 2.7 s for
  `history` (short), 4.0 s for E1. The first turn is ~2 s in all three.
- **H2 right.** Latency grows with the turn number in both tasks (context grows with every page read).
- **H3 right.** Runs of one task differ widely: `faas` 8–20 tool calls, `history` 1–3.
- **Rule outcome:** the talk gives model latency as a range: median 2.7–5.6 s per turn over three tasks,
  ~2 s for the first turn, up to ~11 s late in long sessions.
