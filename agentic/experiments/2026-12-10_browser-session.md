# Browser sessions: one invocation, browser open the whole time (2026-12-10)

**Status:** done (2026-12-11). Run and write-up by Jan Staszewicz.
Hypotheses were locked after the local `test` smoke test, before `small` / `large` and before GCP
(same rule as E3–E5). Experiment number still free (E7 is Elif's state hand-off).

## Question
How much does an AI agent's browser session cost when Chromium stays open for the whole session
(D14), and how much of that bill is the function waiting for the model? Same question as
code-exec (`2026-12-08_code-exec-recordings-and-modes.md` and E3–E5), for the heaviest tool we have.

We do **not** split the session into one call per click. The TA asked to keep the browser open.
The "restart" number below is only an estimate of the other design (new browser every action),
so we can say whether keeping it open was the cheaper choice.

## Agreed rules (group, 2026-12-10)
Same fields as `agentic/compare_invocation_modes.py` (Ahmet; Ivan used them for the E3–E5 re-analysis):
- main metric: `billed_s` (client round trip) and GB-s at 2048 MB; `$` only as extra, GCP list prices
- billed waits: first tool call → final answer (`billed_waits_s`, `billed_waits_n`)
- break-even per turn and per session
- cold = SeBS `is_cold` (real new instance)

Browser-only difference: we keep Ahmet's four modes out. One call per session (D14). Fake websites
stay (Ivan, 2026-12-10), same idea as his web-fetch pseudonet.

## Part 1: recording (Jan)
`agentic/record_browser.py`, minimal loop, Muse (`LLM_*` from the environment). Goals:

| size | site | goal | done when |
|---|---|---|---|
| `test` | contact form | send the form as SeBS | page shows "Hello, SeBS!" |
| `small` | Wikipedia "Serverless computing" (pinned) | list the challenges | answer mentions vendor lock-in |
| `large` | shop, 2 000 products | buy 2 of the cheapest headphones as Ada Lovelace | order page matches `input.py` |

Tools: `navigate`, `snapshot`, `click`, `type`, `select`, `press_key` (role + name). One local
tab for the whole recording. Each action stores `expect` (ok + hash of the page text).

3 Muse runs per size, 2026-12-11 afternoon. All 9 finished with `task_done: True`.
`test` always took 4 turns / 3 actions. `small` varied a lot (5–13 turns; two runs wandered the
Wikipedia chrome before finding "Vendor lock-in"). `large` was steadier (14–16 turns, ~25–30 s of
model waits).

## Part 2: replay
`agentic/replay_browser_session.py`. Per recording, 3 repetitions, modes alternating (D10):

| mode | what runs |
|---|---|
| `session` | window from first action → final answer, waits really slept, tab open |
| `session-nowait` | same window, no waits (browser work alone) |

Break-even (estimate, not a measured split):
`(actions − 1) × restart / billed_waits_n`, with restart = download + unpack + driver + launch +
context + close from `session-nowait`. Leaves out restoring cart / form state, so it is a lower
bound on the real cost of splitting.

| | local | GCP |
|---|---|---|
| platform | SeBS local, arm64 | Cloud Run container (`--system-variant container`), gen2 env, `europe-west1` (D15) |
| config | `configs/example.json` | `agentic/configs/gcp.json` container block: 1 vCPU, concurrency 1 |
| memory / timeout | 2048 MB / 540 s | same |
| runner | manual deploy + replay | `2026-12-10_browser-session_gcp.py` (deploy, replay, always delete) |

GCP packaging: `730.browser/python/Dockerfile.gcp` = SeBS's GCP Python image + Chromium. Plain
`package.sh` does not work on Google's Ubuntu 22.04 image (Debian 13 library names). First build
needed `libatomic1` before `playwright install` (Playwright's Node driver would not start without
it). SeBS picks up `Dockerfile.<deployment>` via a small hook in `sebs/benchmark.py`.

## Smoke test (local `test`, before locking hypotheses)
3 Muse recordings, SeBS local, arm64, 2 GB. Medians of 3:

| recording | session | no waits | waiting share | waits measured / recorded | launch | restart | break-even |
|---|---|---|---|---|---|---|---|
| …145801-r01 | 6.55 s | 1.52 s | 81% | 5.03 / 5.29 s | 0.15 s | 0.89 s | 0.59 s/turn |
| …145847-r01 | 6.07 s | 1.60 s | 73% | 4.46 / 4.43 s | 0.14 s | 0.96 s | 0.64 s/turn |
| …145847-r02 | 6.07 s | 1.62 s | 72% | 4.45 / 4.35 s | 0.16 s | 0.95 s | 0.64 s/turn |

Every action matched. `is_cold` was 0 on every call, including the first after deploy.

## Hypotheses (locked after smoke test)
- **H1.** `session − session-nowait` within ±5% of recorded waits on `small` / `large` too.
- **H2.** Waiting still > half of billed time on `small` / `large`.
- **H3.** Local restart stays ~0.9–1.0 s; break-even near `(actions−1)/turns × 0.95 s` (~0.6 s/turn
  for the test shape). Draft "≥ 1 s locally, well above code-exec" was dropped after the smoke test.
  GCP side of the draft (restart ≥ 2 s) left unchanged and untested until the cloud runs.
- **H4.** Replays match the recordings. Failed actions during recording can show `DIVERGED`
  without the replay having done different work.

*Rule:* Muse turns on `test` were 1.5–2.1 s, above the 0.6 s/turn break-even → keep the browser open
despite billed waiting. Same check on `small` / `large` and on GCP.

## Results

Ran 2026-12-11. Laptop plugged in for local. GCP on Jan's own project (container image cached after
the first build). Functions deleted after each GCP size (D12).

Raw GCP output: `private/2026-12-10_browser-session/` (git-ignored).
Committed copy: `data/2026-12-10_browser-session/` (local + redacted GCP).

### Local

| size | recording | actions | waits | session | no waits | waiting | meas / recorded | break-even | match |
|---|---|---|---|---|---|---|---|---|---|
| test | r01 | 3 | 5.3 s | 6.55 s | 1.52 s | 81% | 5.03 / 5.29 | 0.59 s/turn | 3/3 |
| test | r01b | 3 | 4.4 s | 6.07 s | 1.60 s | 73% | 4.46 / 4.43 | 0.64 s/turn | 3/3 |
| test | r02 | 3 | 4.4 s | 6.07 s | 1.62 s | 72% | 4.45 / 4.35 | 0.64 s/turn | 3/3 |
| small | r01 | 10 | 130.2 s | 163.60 s | 32.81 s | 80% | 130.79 / 130.24 | 1.31 s/turn | 3/3 |
| small | r02 | 4 | 33.9 s | 36.56 s | 2.56 s | 93% | 34.00 / 33.95 | 0.90 s/turn | 3/3 |
| small | r03 | 12 | 138.3 s | 158.13 s | 19.06 s | 87% | 139.07 / 138.34 | 1.38 s/turn | 3/3 |
| large | r01 | 13 | 24.5 s | 28.32 s | 3.09 s | 86% | 25.24 / 24.46 | 0.79 s/turn | 2/3 |
| large | r02 | 14 | 23.0 s | 27.26 s | 3.82 s | 84% | 23.45 / 23.01 | 1.05 s/turn | 1/3 |
| large | r03 | 15 | 28.5 s | 35.71 s | 4.25 s | 80% | 31.46 / 28.47 | 1.00 s/turn | 1/3 |

Local restart (from `session-nowait`): 0.85–1.50 s. Chromium launch alone: 0.14–0.45 s.

### GCP (container, 2048 MB, 1 vCPU)

| size | recording | session | no waits | waiting | meas / recorded | break-even | $ (session) | match |
|---|---|---|---|---|---|---|---|---|
| test | r01 | 7.69 s | 2.38 s | 69% | 5.31 / 5.29 | 0.92 s/turn | $0.00022 | 3/3 |
| test | r01b | 6.52 s | 2.63 s | 68% | 3.89 / 4.43 | 1.01 s/turn | $0.00019 | 3/3 |
| test | r02 | 6.54 s | 1.98 s | 67% | 4.56 / 4.35 | 0.77 s/turn | $0.00019 | 3/3 |
| small | r01 | 164.92 s | 33.84 s | 79% | 131.09 / 130.24 | 1.24 s/turn | $0.00478 | 3/3 |
| small | r02 | 36.97 s | 3.37 s | 92% | 33.60 / 33.95 | 1.10 s/turn | $0.00107 | 3/3 |
| small | r03 | 158.81 s | 20.11 s | 87% | 138.70 / 138.34 | 1.15 s/turn | $0.00461 | 3/3 |
| large | r01 | 32.56 s | 5.62 s | 75% | 26.94 / 24.46 | 1.21 s/turn | $0.00094 | 0/3 |
| large | r02 | 29.78 s | 6.90 s | 77% | 22.88 / 23.01 | 1.28 s/turn | $0.00086 | 0/3 |
| large | r03 | 35.89 s | 7.54 s | 79% | 28.35 / 28.47 | 1.38 s/turn | $0.00104 | 0/3 |

GCP restart: 1.16–1.52 s. Not the ≥ 2 s the draft guessed, but higher than local.
Dollar column uses the shared script's list prices (1 vCPU, 2 GiB, one call + one storage get).

Note: the first GCP `test` run also replayed an old mock recording (no `--only rec`). Ignore that
row in the raw file; the table above is Muse-only.

## Verdict
- **H1 mostly right.** Local: every recording within ±5% except `large` r03 (+10.5%: 31.46 vs 28.47).
  GCP: same pattern; one `test` point was −12% (3.89 vs 4.43). Method still usable; the slope is not
  as clean as E5's 1.024 on code-exec.
- **H2 right.** Waiting share 72–93% local, 67–92% on GCP. Always above half. Long Muse turns on
  Wikipedia dominate (`small` r01/r03 ~160 s billed, ~80–87% waiting).
- **H3 half right.** Local restart ~0.9–1.5 s, break-even 0.59–1.38 s/turn — above Ahmet's local
  code-exec (≤ 0.28 s/turn) and Ivan's local 0.07 s, but **not** "well above" and not ≥ 2 s on GCP
  (we got ~1.2–1.5 s restart, break-even 0.77–1.38 s/turn). Muse turns were still longer than the
  break-even on every recording we have, so keeping the browser open wins under the rule.
- **H4 right on `test`/`small`, wrong on `large`.** Shop replays often disagree on page-text hashes
  (local 1–2/3 matches; GCP 0/3). Timing still looks sane; do not treat `large` match rate as a
  green light for byte-identical replay.

Headline for the report: for the browser, **one invocation with the tab open** is the right
default even though most of the bill is idle waiting. That is the opposite of code-exec, where
splitting wins. Numbers to quote: waiting share ~70–90%, break-even ~0.6–1.4 s per model turn
(local and GCP), GCP cost of a short session ~$0.0002 and of a long Wikipedia wander ~$0.005.

## Known issues / leftovers
- `is_cold` was 0 on every call we saw, local and GCP, including first calls after deploy. Cold
  starts were supposed to be one of the agreed definitions; this flag did not help here. Flag for Ivan.
- macOS local storage: SeBS gave the function `localhost:9011` for RustFS; inside the container that
  is wrong. Workaround was rewriting `address` to `external_address` in `out_storage.json`. Linux
  path is fine.
- Dockerfile needed `libatomic1` before `playwright install --with-deps`.
- Break-even ignores page restore; a real per-action mode would pay more, so our "keep open" conclusion
  is on the safe side.
- Own GCP project for these runs (not `dphpc-sebs`). Prices and region match the shared config;
  absolute `$` are still tiny.

## How to re-run
```bash
# record
.venv/bin/python agentic/record_browser.py test 1 --mock
.venv/bin/python agentic/record_browser.py large 3

# local (arm64 on Apple Silicon)
.venv/bin/sebs storage start all configs/storage.json --output-json out_storage.json
# if the function cannot reach storage on macOS, set address = external_address in out_storage.json
.venv/bin/sebs local start 730.browser test out_730.browser.json --config configs/example.json \
  --storage-configuration out_storage.json --deployments 1 --architecture arm64
.venv/bin/python agentic/replay_browser_session.py 3 --endpoints out_730.browser.json --only rec

# GCP (credentials via GOOGLE_APPLICATION_CREDENTIALS)
SEBS_CMD=.venv/bin/sebs .venv/bin/python agentic/experiments/2026-12-10_browser-session_gcp.py test 3 --only rec
```

Unit checks without a browser: `python agentic/test_browser_session.py`.
