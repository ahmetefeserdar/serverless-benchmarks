# E9: one-call vs per-step on combined agent sessions (2026-12-16)

**Status:** planned. Local hypotheses below were written after a one-run local check of `r01`
(2026-12-15, setup validation, numbers below) and before the full runs. GCP hypotheses are locked
after the local results and before any GCP run.

## Question
Does the rule from E3–E5 (per-step bills less once the model's wait per turn exceeds the platform's
per-call overhead) hold on real multi-tool agent sessions, with fast model turns (E8: 1.7 s median)?

## Setup
- Traces: the 6 combined sessions of E8 (`agentic/traces/combined-tomli-r00..r05.json`):
  9–12 model turns, 11–17 tool calls, one web-fetch call in the first turn beside the first code call.
- Modes (`agentic/replay.py --session-mode`):
  - **one-call:** the code workspace session runs as one invocation of `720.code-exec` (model waits
    inside it are billed); the web-fetch call is its own invocation of `710.web-fetch`, in parallel.
  - **per-step:** every tool call is one invocation; the workspace is saved to and loaded from storage.
- Replayer change (2026-12-16): stateless calls that run in the same model turn as a session tool now
  run beside the session instead of breaking it; `billed_s` = sum of the durations of all invocations
  (parallel calls each count), `tool_s` stays the time on the agent's critical path.
- Metric (team definitions): billed time; one-call is also billed for the final model turn after the
  last tool call (added afterwards, as in the 2026-12-10 re-analysis); break-even per counted turn.
- Local: SeBS local backend, `710.web-fetch` and `720.code-exec` size `test`, laptop plugged in,
  3 repetitions per session and mode, modes alternating.
- GCP: Cloud Functions gen2 `europe-west1`, 512 MB, one request per instance (D11, D13), both functions
  deployed with `sebs benchmark deploy` (web-fetch with `--update-storage` for the TOML page),
  deleted afterwards (D12). Repetitions: 3.

### Local check of `r01` (one run, 2026-12-15)
one-call billed 21.30 s (session 21.05 s incl. 19.98 s of model waits + web-fetch 0.26 s), end to end
24.16 s; per-step billed 2.17 s, end to end 25.12 s. The final model turn (outside both) is not in these
numbers yet.

## Hypotheses: local (written before the full local run)
- **H1.** All replays match the recordings (no `diverged` step).
- **H2.** Per-step bills **8–14×** less than one-call (team metric), in every session.
- **H3.** Per-step is **2–8%** slower end to end.

## Hypotheses: GCP
*(locked after the local results, before the GCP run)*

## Results
*(to be filled)*
