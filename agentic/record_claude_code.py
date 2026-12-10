"""Record Claude Code (a second, well-known agent harness) fixing the planted bug of
720.code-exec, and turn its session into a trace (format v0.1) that replays on serverless.

The model is Muse (as in our minimal loop), reached through a local LiteLLM proxy that
translates Claude Code's Anthropic API calls to Muse's OpenAI-compatible API
(agentic/claude_code_litellm.yaml). So between this and record_code_exec.py only the
harness differs, not the model.

Two tool modes:
  --tools mcp      Claude Code gets only the 720 tools, through agentic/mcp_code_exec.py.
                   Every call is a real invocation of the deployed function (per-step
                   session), so the trace replays 1:1.
  --tools builtin  Claude Code works as usual (Bash, Read, Edit, Grep, Glob, ...) on a local
                   copy of the same bugged workspace. Its calls are translated afterwards into
                   720 ops (Read -> read_file, Edit -> apply_patch, pytest -> run_tests, any
                   other command -> run_command, ...). Bash is limited to an allow-list.

For every recording the converted trace is replayed through the function once to fill in
`expect` (what each step returns on the function), and a second time to check that the
replay is deterministic. The raw Claude Code stream is kept next to the trace.

Run from ~/serverless-benchmark (the run script starts storage and the function), with the
proxy running and its key in ANTHROPIC_AUTH_TOKEN (see the instructions in the README):
  RECORD_ARGS="--tools mcp" DRIVER=agentic/record_claude_code.py ./run-sebs-local.sh 720.code-exec large 3
Arguments: <runs> <benchmark> [--tools mcp|builtin] [--out-dir D] [--max-turns N] [--model M]
           [--claude PATH] [--proxy URL]; extra arguments may come from RECORD_ARGS.
"""
import argparse
import datetime
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from record_code_exec import READ_ONLY, SYSTEM_PROMPT, TASK, expect_from, post_json  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = "codeexec"  # MCP server name -> tools are mcp__codeexec__<op>

# Built-in tools Claude Code may use in builtin mode. Bash only for these command prefixes;
# everything else is denied by Claude Code itself (the model sees the denial, as in normal use).
BUILTIN_ALLOWED = ["Read", "Edit", "MultiEdit", "Write", "Grep", "Glob", "LS", "TodoWrite"] + [
    f"Bash({p}:*)" for p in ("python", "python3", "pip", "pytest", "ruff", "ls", "pwd", "cat", "head", "tail",
                             "wc", "sed -n", "grep", "find", "git diff", "git status")]
ALWAYS_DENIED = ["WebFetch", "WebSearch", "Task", "NotebookEdit"]
BUILTIN_TOOLS = ["Bash", "Read", "Edit", "MultiEdit", "Write", "Grep", "Glob", "LS", "TodoWrite"]

PYTEST_SUITE = re.compile(r"^(python3? -m )?pytest(\s+(-q|-x|-v|-rA|-rf|--tb=\S+|-p\s+no:cacheprovider|tests/?|\.))*\s*$")
RUFF_CHECK = re.compile(r"^(python3? -m )?ruff( check)?(\s+(--no-cache|--quiet|[\w./-]+))*\s*$")
# Output trimming the agent adds after a command ("2>&1 | tail -n 20"): it only shortens what the
# model sees, and the function's tools already return a shortened output.
OUTPUT_TRIM = re.compile(r"(\s+2>&1)?(\s*\|\s*(head|tail)(\s+-n)?(\s+-?\d+)?)?\s*$")


# ---------- running Claude Code ----------

def claude_env(a, run_dir):
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "LLM_API_KEY")}
    env.update({
        "ANTHROPIC_BASE_URL": a.proxy,
        "ANTHROPIC_MODEL": a.model,
        "ANTHROPIC_SMALL_FAST_MODEL": a.model,
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": a.model,
        "ANTHROPIC_DEFAULT_SONNET_MODEL": a.model,
        "ANTHROPIC_DEFAULT_OPUS_MODEL": a.model,
        # A fresh config dir per run: no user settings, memory or CLAUDE.md leak into the harness.
        "CLAUDE_CONFIG_DIR": os.path.join(run_dir, "claude-config"),
        "DISABLE_TELEMETRY": "1",
        "DISABLE_AUTOUPDATER": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    })
    if "ANTHROPIC_AUTH_TOKEN" not in env:
        raise SystemExit("Set ANTHROPIC_AUTH_TOKEN to the LiteLLM proxy key (LITELLM_MASTER_KEY).")
    return env


def run_claude(a, prompt, cwd, env, extra_args, stream_path):
    cmd = [a.claude, "-p", prompt, "--output-format", "stream-json", "--verbose",
           "--model", a.model, "--max-turns", str(a.max_turns),
           "--append-system-prompt", SYSTEM_PROMPT, *extra_args]
    events = []
    t_start = time.time()
    with open(stream_path, "w") as raw, subprocess.Popen(cmd, cwd=cwd, env=env, text=True,
                                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        for line in proc.stdout:
            t = time.time()
            raw.write(json.dumps({"t": t, "line": line.rstrip("\n")}) + "\n")
            try:
                events.append((t, json.loads(line)))
            except json.JSONDecodeError:
                continue
            ev = events[-1][1]
            if ev.get("type") == "assistant":
                for b in ev["message"].get("content", []):
                    if b.get("type") == "tool_use":
                        print(f"    {t - t_start:6.1f}s  {b['name']} {json.dumps(b.get('input'))[:90]}")
                    elif b.get("type") == "text" and b.get("text", "").strip():
                        print(f"    {t - t_start:6.1f}s  says: {b['text'].strip()[:90]}")
        stderr = proc.stderr.read()
    if proc.returncode != 0:
        print(f"  claude exited with {proc.returncode}: {stderr[-500:]}")
    return t_start, events, stderr


# ---------- translating the session ----------

def _rel(path, repo_dir):
    if path and repo_dir and os.path.isabs(path):
        p = os.path.relpath(path, repo_dir)
        return p
    return path or "."


def convert_builtin(name, inp, repo_dir):
    """A built-in Claude Code tool call -> list of (op, args, note). [] = harness-internal."""
    if name == "Read":
        args = {"path": _rel(inp.get("file_path"), repo_dir)}
        if inp.get("offset"):
            args["start_line"] = int(inp["offset"])
        if inp.get("limit"):
            args["max_lines"] = int(inp["limit"])
        return [("read_file", args, None)]
    if name == "Edit":
        note = "replace_all" if inp.get("replace_all") else None
        return [("apply_patch", {"path": _rel(inp.get("file_path"), repo_dir),
                                 "old": inp.get("old_string", ""), "new": inp.get("new_string", "")}, note)]
    if name == "MultiEdit":
        p = _rel(inp.get("file_path"), repo_dir)
        return [("apply_patch", {"path": p, "old": e.get("old_string", ""), "new": e.get("new_string", "")}, None)
                for e in inp.get("edits", [])]
    if name == "Write":
        return [("write_file", {"path": _rel(inp.get("file_path"), repo_dir), "content": inp.get("content", "")}, None)]
    if name == "Grep":
        return [("grep", {"pattern": inp.get("pattern", "")}, "approx: our grep searches all .py files")]
    if name == "Glob":
        return [("list_files", {"path": _rel(inp.get("path"), repo_dir), "pattern": inp.get("pattern")}, None)]
    if name == "LS":
        return [("list_files", {"path": _rel(inp.get("path"), repo_dir)}, None)]
    if name == "Bash":
        cmd = inp.get("command", "").strip()
        if repo_dir:
            cmd = cmd.replace(repo_dir + "/", "").replace(repo_dir, ".")
        cmd = re.sub(r"^cd \.\s*&&\s*", "", cmd)
        # A chain ("pip install ...; python -m pytest ..." or "pytest ... && ruff ...") becomes one op
        # per part, so a test run is not hidden inside an install or a generic command. Only when
        # every part is a known op; anything else stays one run_command.
        parts = [p.strip() for p in re.split(r"\s*(?:&&|;)\s*", cmd) if p.strip()]
        if len(parts) > 1 and "'" not in cmd and '"' not in cmd:
            ops = [_bash_op(p) for p in parts]
            if all(op[0] != "run_command" for op in ops):
                return [(op, args, f"{note}; split from chained command") for op, args, note in ops]
        return [_bash_op(cmd)]
    return []  # TodoWrite and other harness-internal tools: no tool work to replay


def _bash_op(cmd):
    """One shell command -> (op, args, note)."""
    if re.match(r"^(python3? -m )?pip3? install\b", cmd):
        return ("install_deps", {}, f"recorded: {cmd}")
    core = OUTPUT_TRIM.sub("", cmd)
    if PYTEST_SUITE.match(core):
        note = "approx: recorded with -x (stop at first failure)" if re.search(r"\s-x\b", core) else None
        return ("run_tests", {}, f"recorded: {cmd}" + (f"; {note}" if note else ""))
    if RUFF_CHECK.match(core):
        return ("lint", {}, f"recorded: {cmd}; our lint checks the whole repo")
    return ("run_command", {"command": cmd}, None)


def _tool_ops(mode, name, inp, repo_dir):
    if mode == "mcp":
        prefix = f"mcp__{SERVER}__"
        return [(name[len(prefix):], dict(inp), None)] if name.startswith(prefix) else []
    return convert_builtin(name, inp, repo_dir)


def build_steps(events, t_start, mode, repo, repo_dir):
    """Claude Code stream -> trace steps (llm turns with latency, tool calls as 720 ops).

    LLM latency = time from the last tool result (or the start) until the model's next
    response arrives. Several tool calls in one response become a parallel `group` only if
    all of them are read-only (as in record_code_exec.py).
    """
    # 1. Ordered model responses, each with its tool calls; tool results by id.
    responses, results, denied = [], {}, set()
    last_t = t_start
    for t, ev in events:
        if ev.get("type") == "system" and ev.get("subtype") == "permission_denied":
            denied.add(ev.get("tool_use_id"))  # blocked by the harness: never reached a tool
        elif ev.get("type") == "user":
            content = ev.get("message", {}).get("content")
            for b in content if isinstance(content, list) else []:
                if b.get("type") == "tool_result":
                    text = b.get("content")
                    if isinstance(text, list):
                        text = "\n".join(c.get("text", "") for c in text if isinstance(c, dict))
                    results[b.get("tool_use_id")] = {"is_error": bool(b.get("is_error")), "text": text or ""}
            last_t = t
        elif ev.get("type") == "assistant":
            msg = ev["message"]
            if not responses or responses[-1]["id"] != msg.get("id"):  # a new model response
                usage = msg.get("usage") or {}
                responses.append({"id": msg.get("id"), "latency_s": round(t - last_t, 3), "calls": [],
                                  "input_tokens": (usage.get("input_tokens") or 0)
                                  + (usage.get("cache_read_input_tokens") or 0)
                                  + (usage.get("cache_creation_input_tokens") or 0),
                                  "output_tokens": usage.get("output_tokens")})
            for b in msg.get("content", []):
                if b.get("type") == "tool_use":
                    responses[-1]["calls"].append((b["id"], b["name"], b.get("input") or {}))

    # 2. Trace steps.
    steps, group = [], 0
    for resp in responses:
        llm = {"type": "llm", "latency_s": resp["latency_s"],
               # Claude Code's stream reports 0 per message; totals are in the final result event.
               "input_tokens": resp["input_tokens"] or None, "output_tokens": resp["output_tokens"] or None}
        expanded = [(use_id, name, inp, op, args, note)
                    for use_id, name, inp in resp["calls"] if use_id not in denied
                    for op, args, note in _tool_ops(mode, name, inp, repo_dir)]
        # Tool calls the harness handles itself (ToolSearch, TodoWrite, ...) or blocks (permission
        # denied): no tool work to replay, but they explain model turns without a tool step.
        internal = [name for use_id, name, inp in resp["calls"]
                    if use_id not in denied and not _tool_ops(mode, name, inp, repo_dir)]
        if internal:
            llm["harness_calls"] = internal
        blocked = [{"tool": name, "input": inp, "reason": (results.get(use_id, {}).get("text") or "")[:200]}
                   for use_id, name, inp in resp["calls"] if use_id in denied]
        if blocked:
            llm["denied_calls"] = blocked
        steps.append(llm)
        # Parallel only across separate tool calls; the parts of one chained command ran in sequence.
        parallel = (len(expanded) > 1 and len({e[0] for e in expanded}) == len(expanded)
                    and all(e[3] in READ_ONLY for e in expanded))
        group += parallel
        for use_id, name, inp, op, args, note in expanded:
            rec = {"type": "tool", "tool": "code-exec", "session": "ws",
                   "args": {"repo": repo, "op": op, **args}, "recorded_tool": name}
            if parallel:
                rec["group"] = group
            if note:
                rec["note"] = note
            if mode == "builtin":
                rec["recorded_input"] = inp
            res = results.get(use_id, {})
            if res.get("is_error"):
                rec["error"] = (res.get("text") or "error")[:300]
            steps.append(rec)
    for k, s in enumerate(steps, 1):
        s["id"] = k
    return steps, results


# ---------- expect and replay check ----------

def replay(url, payload, steps, with_expect):
    inner = []
    for s in steps:
        if s["type"] == "llm":
            inner.append({"type": "llm", "latency_s": s["latency_s"]})
        elif "error" not in s:
            args = {k: v for k, v in s["args"].items() if k not in ("op", "repo")}
            item = {"type": "tool", "tool": s["args"]["op"], "args": args}
            if with_expect:
                item["expect"] = s.get("expect", {})
            inner.append(item)
    out = post_json(f"http://{url}/", dict(payload, trace=inner, llm_scale=0, return_output=True))
    return out["result"]["result"]


def fill_expect(url, payload, steps):
    first = replay(url, payload, steps, with_expect=False)
    tool_steps = [s for s in steps if s["type"] == "tool" and "error" not in s]
    got_steps = [st for st in first["steps"] if st["type"] == "tool"]
    for s, st in zip(tool_steps, got_steps):
        s["expect"] = expect_from(s["args"]["op"], st.get("got", {}), st.get("output", ""))
        if "error" in st:
            s["replay_error"] = st["error"]
    second = replay(url, payload, steps, with_expect=True)
    bad = [f"{st['tool']}: {st['summary']}" for st in second["steps"]
           if st["type"] == "tool" and not st["matches_recording"]]
    return first, bad


# ---------- main ----------

def load_input_module(bench):
    import glob
    path = glob.glob(f"benchmarks/*/{bench}/input.py")[0]
    spec = importlib.util.spec_from_file_location("bench_input", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def prepare_builtin_workspace(bench, size, task, run_dir):
    """The same bugged workspace as in storage, locally, with a venv for the agent's Bash."""
    mod = load_input_module(bench)
    ws, spec = mod._build_workspace(size, run_dir, task)
    venv = os.path.join(ws, ".venv")
    subprocess.run([sys.executable, "-m", "venv", venv], check=True)
    return ws, os.path.join(ws, "repo"), venv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", type=int)
    ap.add_argument("bench")
    ap.add_argument("--tools", choices=["mcp", "builtin"], default="mcp")
    ap.add_argument("--out-dir", default="../recordings")
    ap.add_argument("--max-turns", type=int, default=30)
    ap.add_argument("--model", default=os.environ.get("CC_MODEL", "muse"),
                    help="model name as defined in the LiteLLM config")
    ap.add_argument("--claude", default=shutil.which("claude") or "claude")
    ap.add_argument("--proxy", default=os.environ.get("ANTHROPIC_BASE_URL", "http://127.0.0.1:4000"))
    a = ap.parse_args(sys.argv[1:] + os.environ.get("RECORD_ARGS", "").split())

    cfg = json.load(open("out_benchmark.json"))
    url, payload = cfg["functions"][0]["url"], cfg["inputs"][0]
    repo, size = payload["repo"], payload.get("size")
    task = payload.get("task", "easy")
    tag = "" if task == "easy" else f"-{task}"
    version = subprocess.run([a.claude, "--version"], capture_output=True, text=True).stdout.strip()
    os.makedirs(a.out_dir, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")

    for r in range(1, a.runs + 1):
        trace_id = f"code-exec-{repo}{tag}-claude-code-{a.tools}-{stamp}-r{r:02d}"
        run_dir = os.path.abspath(os.path.join(a.out_dir, trace_id + ".run"))
        os.makedirs(run_dir)
        env = claude_env(a, run_dir)
        print(f"\n=== {trace_id} (Claude Code {version}, model {a.model} via {a.proxy})")

        if a.tools == "mcp":
            cwd = os.path.join(run_dir, "empty")
            os.makedirs(cwd)
            payload_path = os.path.join(run_dir, "payload.json")
            json.dump(payload, open(payload_path, "w"))
            calls_log = os.path.join(run_dir, "mcp-calls.jsonl")
            mcp_cfg = os.path.join(run_dir, "mcp.json")
            json.dump({"mcpServers": {SERVER: {
                "command": sys.executable,
                "args": [os.path.join(HERE, "mcp_code_exec.py"), url, payload_path, calls_log, trace_id]}}},
                open(mcp_cfg, "w"))
            prompt = TASK.format(repo=repo) + " Use the code-exec tools; the repository is only reachable through them."
            extra = ["--mcp-config", mcp_cfg, "--strict-mcp-config",
                     "--allowedTools", f"mcp__{SERVER}",
                     "--disallowedTools", *(BUILTIN_TOOLS + ALWAYS_DENIED)]
            repo_dir = None
        else:
            ws, repo_dir, venv = prepare_builtin_workspace(a.bench, size, task, run_dir)
            env["PATH"] = os.path.join(venv, "bin") + os.pathsep + env["PATH"]
            env["VIRTUAL_ENV"] = venv
            # Same import setup as inside the function: the library's source dir on PYTHONPATH.
            env["PYTHONPATH"] = os.path.join(repo_dir, payload.get("src", "."))
            prompt = (TASK.format(repo=repo) + " The dependencies (pytest, ruff) are not installed; install them "
                      "offline with: pip install --no-index --find-links ../wheels pytest ruff")
            extra = ["--allowedTools", *BUILTIN_ALLOWED, "--disallowedTools", *ALWAYS_DENIED]
            cwd = repo_dir

        t_start, events, stderr = run_claude(a, prompt, cwd, env, extra, os.path.join(run_dir, "stream.jsonl"))
        steps, results = build_steps(events, t_start, a.tools, repo, repo_dir)
        final = next((ev for _, ev in reversed(events) if ev.get("type") == "result"), {})
        first, bad = fill_expect(url, payload, steps)

        n_llm = sum(s["type"] == "llm" for s in steps)
        trace = {
            "version": "0.1",
            "trace_id": trace_id,
            "task": prompt,
            "source": {"kind": "recorded", "model": os.environ.get("LLM_MODEL_NAME", "muse-spark-1.3-contributor"),
                       "via": "LiteLLM proxy (Anthropic API -> OpenAI-compatible)",
                       "agent": f"claude-code {version}", "tools": f"{a.tools} -> 720.code-exec",
                       "recorded_at": datetime.date.today().isoformat(),
                       "expect_source": "replay on the function"},
            "outcome": {"tests_pass_at_end": first.get("final_tests_passed"),
                        "finished": final.get("subtype") == "success",
                        "answer": (final.get("result") or "")[:500],
                        "llm_turns": n_llm, "tool_calls": len(steps) - n_llm,
                        "failed_tool_calls": sum(1 for s in steps if "error" in s),
                        "denied_by_harness": sum(len(s.get("denied_calls", [])) for s in steps),
                        # Totals from Claude Code's result event (input includes tokens read from cache).
                        "input_tokens": sum((final.get("usage") or {}).get(k) or 0 for k in
                                            ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")),
                        "cached_input_tokens": (final.get("usage") or {}).get("cache_read_input_tokens"),
                        "output_tokens": (final.get("usage") or {}).get("output_tokens"),
                        "harness_turns": final.get("num_turns"),
                        "harness_duration_s": round(events[-1][0] - t_start, 2) if events else None,
                        "replay_matches": not bad},
            "size": size,
            "task_variant": task,
            "steps": steps,
        }
        path = os.path.join(a.out_dir, f"{trace_id}.json")
        json.dump(trace, open(path, "w"), indent=2)
        print(f"wrote {path}: {n_llm} llm turns, {len(steps) - n_llm} tool calls "
              f"({trace['outcome']['failed_tool_calls']} failed), tests pass at end (replay): "
              f"{trace['outcome']['tests_pass_at_end']}, replay check: {'OK' if not bad else bad[:3]}")


if __name__ == "__main__":
    main()
