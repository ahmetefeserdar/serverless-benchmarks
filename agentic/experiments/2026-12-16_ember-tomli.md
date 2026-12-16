# E12: same task, another model, combined tomli sessions with Muse Ember (2026-12-16)

**Status:** planned. Hypotheses committed before any run.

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
(pending)
