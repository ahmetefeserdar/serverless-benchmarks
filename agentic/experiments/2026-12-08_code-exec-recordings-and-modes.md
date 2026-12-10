# Code-exec: recorded agent sessions and invocation modes (2026-12-08/09)

**Status:** done. Data in [`data/2026-12-08_code-exec/`](data/2026-12-08_code-exec/).
Results re-analysed on 2026-12-10 with the definitions agreed in the team (see Method); no new runs.

## Questions
1. What do real coding-agent sessions on `720.code-exec` look like (turns, tool calls, model
   waits), with the same model under different harnesses?
2. How should a session's tool calls be mapped to function invocations? Compared modes:
   - **session**: the whole session in one invocation; the function waits through the model's
     turns, so those waits are billed.
   - **reply**: one invocation per model reply (all tool calls of that reply together).
   - **step**: one invocation per tool call.
   - **no-reuse** (called `step-cold` before 2026-12-10): one invocation per tool call, and nothing
     is reused between calls (installed dependencies reinstalled from storage each time). A worst-case
     bound for splitting, not a measured cold start.

   In reply and step the repository is loaded from object storage at the start of each call and saved
   back if the call changed it. Installed dependencies stay in the container's `/tmp`.

## Part 1: recording sessions

### Task
Each session starts from the same bugged repository and this prompt:
*"The test suite of the repository {repo} fails. Find the bug and fix it."*
The system prompt (`SYSTEM_PROMPT` in `agentic/record_code_exec.py`) says: never edit tests, make a
minimal change, lint once at the end, answer with one sentence. The agent is **not** told what or how
many bugs there are.

| task | repository (pinned, SHA-256 in `input.py`) | planted bug(s) | tests failing at start |
|---|---|---|---|
| tomli (`test`) | tomli 2.0.1 | `true` parsed as `False` (`_parser.py`) | 1 |
| click easy (`large`) | click 8.1.7 | `"yes"` missing from the true values (`types.py`) | 1 |
| click hard (`large`, `CODE_EXEC_TASK=hard`) | click 8.1.7 | `<=` → `<` in help layout (`formatting.py`) **and** swapped max-bound comparison (`types.py`) | 15 |

Tools: pytest 8.3.3 and ruff 0.6.9 plus dependencies, pinned wheels shipped in the workspace and
installed offline. click's `tests/test_termui.py::test_fast_edit` is deselected everywhere: it uses
the external `sed` program as an editor, and GCP's Python runtime has no `sed`.

### Model
| | |
|---|---|
| model | Muse, `muse-spark-1.3-contributor` (reasoning model) |
| API | Meta's OpenAI-compatible chat completions API; key and URL from the environment (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`), never in the repository |
| sampling | API defaults (no temperature or max-token settings sent) |
| recorded | 2026-12-08, sessions started between 21:23 and 22:35 CET |

### Harnesses
| harness | how it runs | tools | max turns |
|---|---|---|---|
| **minimal loop** (`record_code_exec.py`) | the minimal loop of `agentic/record.py` (chat completions, parallel tool calls run in threads, tool errors returned to the model) with the coding tools | `install_deps, run_tests, list_files, grep, read_file, apply_patch, lint`; every call runs on the 720 function (one call per tool call, workspace saved when changed) | 30 (easy), 40 (hard) |
| **Claude Code, our tools** (`record_claude_code.py --tools mcp`) | Claude Code 2.1.339 in print mode (`-p --output-format stream-json --verbose`), empty working directory, `--strict-mcp-config`, only `mcp__codeexec` allowed, all built-in tools disallowed | the same 720 tools through a stdio MCP server (`mcp_code_exec.py`), every call runs on the function | 30 (easy), 40 (hard) |
| **Claude Code, own tools** (`record_claude_code.py --tools builtin`) | Claude Code 2.1.339 in a local copy of the same bugged workspace with a venv | Read, Edit, MultiEdit, Write, Grep, Glob, LS, TodoWrite, and Bash only for `python, python3, pip, pytest, ruff, ls, pwd, cat, head, tail, wc, sed -n, grep, find, git diff, git status`; WebFetch, WebSearch, Task, NotebookEdit denied. Calls are translated to 720 ops afterwards (rules below) | 30 (easy), 40 (hard) |

Claude Code settings common to both modes:
- **Model:** reaches Muse through a **LiteLLM proxy** (v1.112.3, config `agentic/claude_code_litellm.yaml`).
  The proxy maps every model name to `openai/muse-spark-1.3-contributor` and drops parameters the
  OpenAI-compatible API does not accept.
- **Environment:** `ANTHROPIC_BASE_URL=http://127.0.0.1:4000`, `ANTHROPIC_AUTH_TOKEN` = the proxy's
  local master key, `ANTHROPIC_MODEL` and the small/haiku/sonnet/opus model variables set to `muse`.
- **Isolation:** a fresh `CLAUDE_CONFIG_DIR` per run, so no user settings, memory or `CLAUDE.md` leak
  in. Telemetry, autoupdate and non-essential traffic are off. `ANTHROPIC_API_KEY` is removed from
  the environment.
- **Prompts:** the system prompt above is passed with `--append-system-prompt`.

Translation of Claude Code's own tools (`convert_builtin` in `record_claude_code.py`):
| Claude Code call | 720 op |
|---|---|
| Read | `read_file` (with offset/limit as line range) |
| Edit, MultiEdit | `apply_patch` (one per edit) |
| Write | `write_file` |
| Grep | `grep` (approximate: ours searches all .py files) |
| Glob, LS | `list_files` |
| Bash `pip install …` | `install_deps` |
| Bash full pytest run | `run_tests` (a trailing `\| head/tail` is ignored; `-x` noted as approximate) |
| Bash `ruff check …` | `lint` |
| any other Bash command | `run_command` (replayed as a shell command in the repo) |
| chained Bash (`a && b`, `a; b`) | one op per part, if every part is one of the ops above |
| ToolSearch, TodoWrite | not replayed; listed as `harness_calls` on the model turn |
| calls blocked by Claude Code's permissions | not replayed; listed as `denied_calls` |

### Trace format
Version 0.1, as in `agentic/`:
- **Model turns:** `llm` steps with `latency_s` and tokens. Claude Code reports tokens only per
  session; those are in `outcome`.
- **Tool calls:** `tool` steps with `args.op`, `expect` and `group` (parallel read-only calls).
- **`expect`:** filled by replaying the session on the function, then checked by a second replay
  (`outcome.replay_matches`). Re-derived on 2026-12-09 after deselecting `test_fast_edit` (only test
  counts changed, by one).
- **Latency:** the time from the last tool result to the next model response.

### Recorded sessions
| task | harness | runs | fixed | model turns | tool calls | median wait per turn | input tokens |
|---|---|---|---|---|---|---|---|
| tomli | minimal / CC our tools / CC own tools | 1 / 1 / 1 | 3/3 | 11–13 | 9–15 | 1.7–1.8 s | 147k–213k |
| click easy | minimal | 3 | 3/3 | 9–11 | 8–10 | 1.3–1.5 s | 27k–50k |
| click easy | CC our tools | 3 | 3/3 | 12–13 | 9–10 | 1.1–2.0 s | 144k–188k |
| click easy | CC own tools | 3 | 3/3 | 6–9 | 7–8 | 1.5–1.9 s | 76k–116k |
| click hard | minimal | 3 | **2/3** (one ran out of turns) | 28–40 | 37–45 | 5.2–7.5 s | 733k–1.02M |
| click hard | CC our tools | 1 | 1/1 | 34 | 37 | 2.4 s | 1.33M |
| click hard | CC own tools | 1 | 1/1 | 29 | 27 (+2 blocked by permissions) | 2.2 s | 897k |

(Input tokens include tokens read from cache. Claude Code sends long system prompts and tool
descriptions, so most of its input is cached.)

Not in the repository: the full model conversations (`*.transcript.json`) and Claude Code's raw
streams. They stay with the recorder until the terms for publishing raw Muse output are clear.

## Part 2: invocation modes

### Method
`agentic/compare_invocation_modes.py` replays each recorded session in the four modes on a deployed
720 function:
- **Waits:** the function runs with `llm_scale=0`; the recorded model waits are added afterwards.
  With `SLEEP_WAITS=1` (used on GCP) the client also really sleeps them before each call of the split
  modes, so the platform may stop idle instances as in real use.
Definitions (agreed in the team on 2026-12-10, same as in Ivan's experiments):
- **Billed time (main metric):** the sum of client round trips of the invocations. In `session` it
  also contains the model waits **from the first tool call through the model's final answer**: the
  function only has to start at the first tool call, and it can only stop when the model answers
  without calling a tool, because the agent cannot know which tool call is the last. Waits before
  the first tool call are not billed.
  This is measured by the client, so it includes the network round trip of every call (about 80 ms
  to GCP). The platform bills only the time inside the function, rounded up to 100 ms per call
  (Cloud Run). Per call the two are close; over many calls the client number is a little higher,
  which makes the split modes look slightly worse than they are: a conservative error.
- **Break-even:** the model wait per counted turn at which `step` and `session` are billed the
  same, given with the number of counted waits (`billed_waits_n`); their product is the break-even
  per session (`breakeven_wait_per_session_s`).
- **Cold start:** a call that started a new instance (`cold_calls`, from SeBS's `is_cold`).
  `no-reuse` is a separate worst-case mode, not a cold start.
- **Cost (secondary):** only with the platform's own list prices, stored in every result file. GCP:
  Cloud Run functions request-based billing in Tier 1 regions ($0.000024 per vCPU-s, $0.0000025 per
  GiB-s, $0.40 per million requests; 1 vCPU, 0.5 GiB) and Cloud Storage Standard regional ($0.005
  per 1000 writes, $0.0004 per 1000 reads), read 2026-12-10, free tier not subtracted. No cost for
  local runs.

### Platforms
| | local | GCP |
|---|---|---|
| when | 2026-12-08, finished 22:43–23:15 CET | 2026-12-08 evening – 2026-12-09 02:56 CET |
| platform | SeBS local backend (Docker Desktop, WSL2), RustFS object storage, function image Python 3.11 | Google Cloud Functions gen2, `europe-west1`, Cloud Storage |
| function | 720.code-exec, config memory 256 MB (the local backend does not enforce it) | 512 MB, 1 vCPU, platform concurrency 1, worker concurrency 1, 8 threads, min 0 / max 20 instances, CPU boost off, CPU throttling on, timeout 120 s |
| deployment | `run-sebs-local.sh` + `sebs local start` | `sebs benchmark deploy … --memory 512 --update-storage` with the GCP config of `agentic/integration` (`agentic/configs/gcp.json`) |
| client | same machine | the recording laptop (Europe, home internet; warm round trip to the function ~80 ms) |
| repeats | 3 (medians) | 1 |
| model waits | added (not slept) | slept by the client (`SLEEP_WAITS=1`) |
| click tests | 589 (before `test_fast_edit` was deselected; timing difference negligible) | 588 |

Machine: AMD Ryzen 5 5600 (6 cores, 12 threads), 7 GB memory available to WSL2. Ubuntu 26.04.1 under
WSL2 (kernel 6.18). SeBS run with Python 3.11.18, recorders with Python 3.14. Google Cloud SDK 595.0.0.

### Results
Every session replays correctly (all checks match the recording) in all four modes, on both platforms.

Billed time, one call per session ÷ one call per tool call (range over the sessions of a group):
| sessions | median wait per turn | local | GCP |
|---|---|---|---|
| tomli (3) | 1.7–1.8 s | 3.3–5.2× | 2.1–2.6× |
| click easy (9) | 1.1–2.0 s | 3.0–4.6× | 1.8–2.3× |
| click hard, Claude Code (2) | 2.2–2.4 s | 8.2–15× | 3.5–5.4× |
| click hard, minimal loop (3) | 5.2–7.5 s | 33–47× | 12–17× |

**Main findings:**
- **Break-even wait per turn:** at most 0.34 s locally and 0.23–0.66 s on GCP (1.6–10 s per
  session). Every recorded session's model waits are far above that. One local session has a
  negative break-even: there the single long call was slower than all per-step calls together.
- **reply vs step:** within ~10% of each other in most sessions. Loading the repository in a warm
  container is cheap, and running the tools dominates.
- **no-reuse:** costs 2–5× more than step. It is still cheaper than session for the long-wait
  sessions, but not for every short one.
- **New instances on GCP:** 4 of about 850 calls in the split modes started a new instance during
  the model waits. Each added several seconds of dependency reinstall. With one repeat this
  frequency is anecdotal.

Per-session numbers: `results/local/*.json`, `results/gcp/*.json` (per mode: calls, billed_s, own_s,
e2e_s, load_s, save_s, tools_s, cost_usd, cold_calls, matches, tests_pass_at_end; per session:
billed_waits_s/_n and break-even per turn and per session). The local runs predate the cold-start
count, so they have no `cold_calls`.

## Reproducing
From `serverless-benchmarks/`, with `run-sebs-local.sh` one directory up (see `RECORDING_CODE_EXEC.md`):

```bash
# Record (needs the model key in the environment; Claude Code also needs the LiteLLM proxy:
#   litellm --config agentic/claude_code_litellm.yaml --port 4000)
DRIVER=agentic/record_code_exec.py ./run-sebs-local.sh 720.code-exec large 3
RECORD_ARGS="--tools mcp" DRIVER=agentic/record_claude_code.py ./run-sebs-local.sh 720.code-exec large 3
RECORD_ARGS="--tools builtin" DRIVER=agentic/record_claude_code.py ./run-sebs-local.sh 720.code-exec large 3
CODE_EXEC_TASK=hard RECORD_ARGS="--max-turns 40" DRIVER=agentic/record_code_exec.py ./run-sebs-local.sh 720.code-exec large 3

# Compare modes locally (RECORDINGS points at the traces)
RECORDINGS=agentic/experiments/data/2026-12-08_code-exec/traces \
  DRIVER=agentic/compare_invocation_modes.py ./run-sebs-local.sh 720.code-exec large 3

# Compare modes on GCP: deploy with `sebs benchmark deploy` (as above), then
ENDPOINTS=<endpoints.json> RESULTS=<dir> PLATFORM=gcp SLEEP_WAITS=1 RECORDINGS=... \
  python agentic/compare_invocation_modes.py 1
# and delete the function afterwards (it is publicly callable).

# Re-analyse a results file with the current definitions (no function calls)
REANALYZE=agentic/experiments/data/2026-12-08_code-exec/results/gcp/modes-recorded-tomli-2.0.1.json \
  RECORDINGS=agentic/experiments/data/2026-12-08_code-exec/traces python agentic/compare_invocation_modes.py
```

GCP project setup needed on a new account:
- Allow service-account key creation on the project (new organizations block it by default).
- Give the default compute service account `roles/cloudbuild.builds.builder`.
- Give SeBS's service account Editor and Run Admin.
- Always deploy with `--update-storage`. Otherwise SeBS uploads a benchmark's input only once and
  skips the other sizes and tasks.

Recorded sessions are not deterministic: the same model, task and harness gave sessions of different
lengths, and one hard run failed. Re-recording gives new sessions with the same statistical shape,
not the same traces. The replays of these traces are deterministic in what they compute.

### Check against the GCP bill
Billing report of the project for 2026-12-01 to 12-10 (all GCP runs of this experiment, plus smoke
tests and one failed run before `test_fast_edit` was deselected):
| | billed by GCP | in the result files |
|---|---|---|
| function calls | 1,128 | 871 |
| function time | 2,286 vCPU-s, 1,118 GiB-s | 1,636 s (client-measured) |
| cost | CHF 0.05, covered by the free tier | — |

The difference is the calls not in the result files (failed run, smoke tests, warm-up calls) and the
100 ms rounding and instance start-up time that GCP bills. Pricing the billed usage with the price
list in the script (2,286 × ($0.000024 + 0.5 × $0.0000025) + 1,128 × $0.40/M ≈ $0.058) gives the
amount GCP charged, so the cost column uses the right prices. Memory is billed at ~0.49 GiB per
vCPU-second, i.e. the configured 512 MB.

## Limitations
- One run per harness for tomli and for Claude Code on the hard task; three otherwise.
- GCP results are a single repeat, so cold-start frequency is not established.
- The local and GCP clients differ (same machine vs. laptop → Belgium).
- Billed time is client-measured (includes the network round trip; see Method), not the platform's
  own per-call billing. Per call the difference is small, and it works against the split modes.
