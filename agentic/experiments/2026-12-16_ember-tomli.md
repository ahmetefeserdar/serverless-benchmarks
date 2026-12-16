# E12: same task, another model, combined tomli sessions with Muse Ember (2026-12-16)

**Status:** recorded 2026-12-16 15:44–16:08 (tomli r00–r05, click hard r01–r03, all completed).
Hypotheses committed before any run (31cd780e; E12b 26aa72cb). Replays: E11.

## Question
At the midterm Copik suggested trying the newer Muse model as well ("slightly pricier, possibly
better"), and different models as a source of different trajectories. The shared key lists
`muse-ember-1.1`; we assume this is the model he meant (the transcript says "Amber"; not confirmed).
E12 records E8's task with the same harness and tools and changes only the model, to see whether the
model moves the per-turn wait, and with it where a workload sits relative to the break-even.

## Setup
- Recorder: `agentic/record.py --model muse-ember-1.1 --code-exec out_720.tomli.json` (minimal loop, same
  code as E8; `--model` only overrides the model name sent to the API).
- Functions: `710.web-fetch` size `test` and `720.code-exec` size `test` (tomli-2.0.1, E8's planted bug),
  SeBS local backend, its own `720.code-exec` container (E10 runs at the same time on another one).
- Task: E8's text, unchanged: "The test suite of the repository tomli-2.0.1 fails. First read the
  Wikipedia article on TOML (https://en.wikipedia.org/wiki/TOML) to understand the format, then find
  the bug and fix it."
- 1 smoke run (`r00`), then up to 5 runs before 17:00 CET (Ember may stay available after; not known).
  Traces: `agentic/traces/combined-tomli-ember-rNN.json`.
- Laptop on battery (deviation from D11). The recording keeps the model waits (measured against the
  remote API) and the tool sequence; the replays re-execute the tools, so local CPU speed during
  recording does not enter the results. Replays of these traces run plugged in.

## Hypotheses (written before running)
- **H0 (tool calling works).** Ember accepts the `tools` parameter and returns tool calls. If not, E12
  stops after the smoke run and is reported as a negative result.
- **H1 (the task works).** At least 3 of 5 sessions read the page and end with all tests passing; the
  code replay check matches.
- **H2 (shape).** Like E8: 8–15 model turns, 9–20 tool calls, 1 web-fetch call per session.
- **H3 (latency).** Ember is the larger, pricier model: median model latency per turn 2–4 s, i.e.
  1.2–2.3× Spark's 1.72 s on the same task (E8).

*Rule:* if the two models' medians differ by less than 30%, the talk/report says the model choice moved
the per-turn wait little on this task; otherwise the model is listed beside the harness as a factor that
moves a workload relative to the break-even.

## E12b: Ember on click hard (added 2026-12-16 15:50, before these runs)
The tomli runs (r00–r05, done) are short, so the two models are hard to tell apart there. E12b runs
E10's task (combined web-fetch + code-exec on click hard, same task text, `--max-turns 45`) with
`muse-ember-1.1`: 2–3 sessions, sequential, at the same time as the E10 Spark runs and on the same
`720.code-exec` container (SeBS reuses one container per benchmark locally; every session has its own
workspace key). Traces: `agentic/traces/combined-click-hard-ember-rNN.json`.
- **H4 (the task works).** At least 2 of 3 sessions end with all tests passing within 45 turns.
- **H5 (latency).** Ember's median per turn lies within ±30% of the E10 Spark sessions' median on the
  same task (tomli: 1.41 vs 1.61 s), so between 5 and 13 s.
*Rule:* as for H3: a difference above 30% lists the model as a factor; below, the model is reported as
moving the wait little on both tasks.

## Results
| task | model | sessions fixed | turns | tool calls | web-fetch | median per turn | model time per session | input tokens |
|---|---|---|---|---|---|---|---|---|
| tomli | Ember r00–r05 | 6/6 | 8–10 | 10–12 | 1 | **1.41 s** (p95 2.95) | 11.9–25.3 s | 108k–121k |
| tomli | Spark (E8, r00–r05) | 6/6 | 9–12 | 11–17 | 1 | 1.61 s (p95 5.48) | 17.1–28.6 s | |
| click hard | Ember r01–r03 | 3/3 | 17–29 | 20–38 | 1–5 | **2.02 s** (p95 6.92) | 37.3–85.2 s | 317k–1.27M |
| click hard | Spark (E10, r00–r08) | 9/9 | 20–44 | 24–50 | 2–7 | 7.96 s (p95 34.9) | 179–784 s | 454k–1.88M |

All code replay checks match. Ember tokens: 2.83M in, 42k out (price on the shared key not known).
Deviation: the plan said the tomli sessions run on their own `720.code-exec` container; SeBS reused the
one local container for both repositories (the input selects the repository), so E12 and E10 sessions
shared it at the same time, each with its own workspace key. Laptop on battery (see E10).

## Verdict
- **H0 right.** Ember takes the `tools` parameter and returns (parallel) tool calls.
- **H1 right.** 6 of 6 tomli sessions read the page and fixed the bug.
- **H2 right.** 8–10 turns, 10–12 tool calls, 1 web-fetch each.
- **H3 wrong.** Ember is not slower: 1.41 s per turn vs Spark's 1.61 s on the same sessions' pooled
  turns (−12%). *Rule:* below 30%, so on tomli the model moved the per-turn wait little.
- **H4 right.** 3 of 3 click hard sessions fixed both bugs, in fewer turns than Spark (17–29 vs 20–44).
- **H5 wrong.** Ember 2.02 s per turn vs Spark 7.96 s: 3.9× faster, far outside ±30%. *Rule:* the model
  is listed as a factor. Ember's wait barely grows from the small to the large repository (1.41 → 2.02 s),
  Spark's grows 4.9× (1.61 → 7.96 s), so the gap only shows on long sessions. Model time per session:
  Ember 37–85 s vs Spark 179–784 s.
- **Confounder.** Spark ran on its last day (see E10: slower than on 12-08); the Ember and Spark
  sessions overlapped in time, so both saw the same laptop and network.
- **Meaning for the break-even.** Ember's 2.0 s per turn is above the GCP stable break-even (0.72 s per
  turn) and below the instance-churn one (2.44 s): with Ember, per-step stays cheaper on a stable
  deployment, but under churn the choice can flip. To be checked with replays (E11).
