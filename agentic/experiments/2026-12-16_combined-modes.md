# E9: one-call vs per-step on combined agent sessions (2026-12-16)

**Status:** done (2026-12-16). Local hypotheses were written after a one-run local check of `r01`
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

## Results: local (2026-12-16, plugged in, 36 replays)
Billed with the team metric (final model turn added to one-call); medians of 3; counted turns and
model waits from the first tool call to the final answer.

| session | turns | waits | one-call billed | per-step billed | ratio | per-step end to end | break-even per turn |
|---|---|---|---|---|---|---|---|
| r00 | 9 | 15.2 s | 16.47 s | 1.99 s | 8.3× | +4.1% | 0.084 s |
| r01 | 8 | 21.3 s | 22.52 s | 2.13 s | 10.6× | +3.7% | 0.114 s |
| r02 | 8 | 16.2 s | 17.45 s | 2.10 s | 8.3× | +4.5% | 0.111 s |
| r03 | 9 | 18.3 s | 19.51 s | 2.03 s | 9.6× | +3.8% | 0.089 s |
| r04 | 11 | 27.1 s | 28.34 s | 2.38 s | 11.9× | +3.9% | 0.105 s |
| r05 | 10 | 22.1 s | 23.37 s | 2.27 s | 10.3× | +4.1% | 0.104 s |

No replay diverged, no cold call (local containers stay warm). Repetitions within ±1%.

### Verdict: local
- **H1 right.** 36 of 36 replays match the recordings.
- **H2 right.** Per-step bills 8.3–11.9× less (predicted 8–14×).
- **H3 right.** Per-step is 3.7–4.5% slower end to end (predicted 2–8%).
- Break-even 0.08–0.11 s per turn, in line with E3 (0.07 s) and Ahmet's local sessions (≤ 0.28 s).
  Real turns in these sessions take 1.7 s, far above it.

## Hypotheses: GCP (locked 2026-12-16 after the local results, before any GCP run)
Model from E5 (stable deployment): tool work on GCP is ~5× the local one, per-step pays ~0.3 s per
call for round trip, workspace restore and save. These sessions have 12–18 calls, so per-step's
overhead is ~3–5 s; one-call carries the 15–27 s of model waits.
- **H4.** All replays match the recordings (the TOML page is uploaded with `--update-storage`).
- **H5.** Per-step bills **2–4×** less than one-call in every session.
- **H6.** Break-even **0.2–0.6 s** per counted turn; real turns (1.7 s median) stay above it.
- **H7.** Per-step is **10–25%** slower end to end (more calls than E5's session, each with a round trip).
- **H8.** At most one cold call per session after the first replay of each function (stable deployment).
*Rule:* if H5 holds, the talk's integration slide says "on a real multi-tool session, splitting still
pays on GCP, by N×, at an end-to-end cost of M%". If per-step is not cheaper, the slide shows the
crossover and we explain it with the per-call overhead (E5, Elif's E7).

## Results: GCP (2026-12-16 12:20–12:42 CET, plugged in, 36 replays)
Setup problems before the run (fixed, not part of the data): the tomli workspace archive was not in
Cloud Storage (earlier GCP runs had uploaded only the `large` inputs) → `720.code-exec` redeployed with
`--update-storage`; a one-run check of `r01` (per-step, scale 0) then passed. Raw outputs in the
git-ignored `private/`; committed copy without addresses and project id: `data/2026-12-16_combined-modes/gcp/`.
Both functions deleted after the run.

| session | turns | waits | one-call billed | per-step billed | ratio | per-step end to end | break-even per turn |
|---|---|---|---|---|---|---|---|
| r00 | 9 | 15.2 s | 21.08 s | 12.78 s | 1.65× | +30.8% | 0.77 s |
| r01 | 8 | 21.3 s | 27.22 s | 13.99 s | 1.94× | +28.7% | 1.01 s |
| r02 | 8 | 16.2 s | 21.89 s | 13.43 s | 1.63× | +34.2% | 0.97 s |
| r03 | 9 | 18.3 s | 24.00 s | 12.88 s | 1.86× | +28.6% | 0.80 s |
| r04 | 11 | 27.1 s | 32.96 s | 17.09 s | 1.93× | +33.6% | 1.02 s |
| r05 | 10 | 22.1 s | 28.03 s | 15.09 s | 1.86× | +31.0% | 0.92 s |

No replay diverged. One cold call in 36 replays (first call of `r00` per-step, repetition 2).

**Where per-step's overhead comes from** (medians over the 18 per-step replays, 12 code calls + 1 web-fetch):
sum of call durations 14.09 s, of which 10.57 s inside the functions; workspace restore (download +
extract) **4.61 s ≈ 0.38 s per call**, saves 1.00 s; the remaining 3.5 s is round trips and platform time
(~0.27 s per call). One-call's session invocation spends only 4.68 s in the function besides its model waits.
The ~0.4 s per hand-off matches Elif's E7 (storage hand-off of a 0.2–0.4 MB state on GCP: ~0.42 s).

## Verdict: GCP
- **H4 right.** 36 of 36 replays match the recordings.
- **H5 wrong, direction right.** Per-step bills **1.6–1.9×** less in every session (predicted 2–4×). The
  tool work on GCP was heavier than assumed (`install_deps` 5 s instead of 0.6 s locally) and per-step pays
  ~0.65 s per call (restore + round trip), about twice E5's estimate, over 12–18 calls.
- **H6 wrong.** Break-even **0.77–1.02 s per turn** (predicted 0.2–0.6 s). Still below the sessions' real
  model turns (median 1.7 s), so per-step stays cheaper, but with less margin than in E5 (0.72 s/turn).
- **H7 wrong.** Per-step is **29–34% slower** end to end (predicted 10–25%): every call adds ~0.65 s to the
  agent's critical path.
- **H8 right.** One cold call in 18 per-step replays.
- **Rule outcome:** H5's direction held, so the integration slide says: *on a real multi-tool session,
  splitting still pays on GCP, by 1.6–1.9×, at an end-to-end cost of ~30%*. The margin shrinks with fast
  model turns and many tool calls per turn; the per-call price is mostly the workspace hand-off (E7).
- Locally the same sessions gave 8–12× and +4%: the platform's per-call overhead decides.
