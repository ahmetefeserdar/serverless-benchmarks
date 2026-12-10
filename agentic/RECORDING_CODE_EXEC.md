# Recording real code-exec sessions

Real agent sessions for `720.code-exec`: a model gets the bugged repository (the planted
one-line bug of the chosen size) and the task "the tests fail, fix the bug". We record with
two harnesses and the same model (Muse Spark 1.3 Contributor), so harness behaviour can be
compared:

| harness | script | tools the model sees | how tool calls run while recording |
|---|---|---|---|
| minimal loop (as `record.py`) | `record_code_exec.py` | the 720 tools | each call = one 720 invocation (per-step session) |
| Claude Code, `--tools mcp` | `record_claude_code.py` | the 720 tools via MCP (`mcp_code_exec.py`) | each call = one 720 invocation (per-step session) |
| Claude Code, `--tools builtin` | `record_claude_code.py` | its own Bash, Read, Edit, Grep, Glob, ... | locally on a copy of the same workspace; translated to 720 ops afterwards |

The 720 tools: `install_deps`, `run_tests`, `list_files`, `grep`, `read_file`, `apply_patch`,
`lint` (plus `write_file` and `run_command`, used only for translated Claude Code calls).

Every trace is checked by replaying it on the function (`outcome.replay_matches`).
`outcome.tests_pass_at_end` says whether the model actually fixed the bug; failed attempts
are kept, real agents fail too. Traces and raw logs go to `../recordings/` (outside the repo).

Translation in builtin mode: `Read` → `read_file`, `Edit`/`MultiEdit` → `apply_patch`,
`Write` → `write_file`, `Grep` → `grep` (approximate: our grep searches all `.py` files),
`Glob`/`LS` → `list_files`, `pip install …` → `install_deps`, full-suite `pytest` →
`run_tests`, `ruff check .` → `lint`, any other command → `run_command` (replayed as is).
Bash is limited to an allow-list (python, pip, pytest, ruff, ls, cat, head, tail, wc,
sed -n, grep, find, git diff/status); other commands are denied by Claude Code and kept in
the trace as failed calls. `expect` values come from replaying on the function
(`source.expect_source`).

## Setup (once)

```bash
curl -fsSL https://claude.ai/install.sh | bash          # Claude Code CLI
uv tool install 'litellm[proxy]'                          # proxy for Claude Code -> Muse
```

## Minimal loop

```bash
cd ~/serverless-benchmark
export LLM_BASE_URL=https://api.meta.ai/v1 LLM_MODEL=muse-spark-1.3-contributor
read -rs LLM_API_KEY && export LLM_API_KEY       # paste the key; not shown, not in history
DRIVER=agentic/record_code_exec.py ./run-sebs-local.sh 720.code-exec large 5
```

## Claude Code

Terminal 1, the proxy (keeps running):

```bash
cd ~/serverless-benchmark/serverless-benchmarks
export LLM_BASE_URL=https://api.meta.ai/v1 LITELLM_MASTER_KEY=sk-local-recording
read -rs LLM_API_KEY && export LLM_API_KEY
litellm --config agentic/claude_code_litellm.yaml --host 127.0.0.1 --port 4000
```

Terminal 2, the recordings:

```bash
cd ~/serverless-benchmark
export ANTHROPIC_AUTH_TOKEN=sk-local-recording
RECORD_ARGS="--tools mcp" DRIVER=agentic/record_claude_code.py ./run-sebs-local.sh 720.code-exec large 3
RECORD_ARGS="--tools builtin" DRIVER=agentic/record_claude_code.py ./run-sebs-local.sh 720.code-exec large 3
```

Claude Code runs with a fresh config directory per recording, so no user settings, memory or
CLAUDE.md influence it, and every model name it asks for is routed to Muse by the proxy.

## Testing without a model

```bash
RECORD_ARGS=--mock DRIVER=agentic/record_code_exec.py ./run-sebs-local.sh 720.code-exec test 1
DRIVER=agentic/test_claude_code_recorder.py ./run-sebs-local.sh 720.code-exec large 1
```
