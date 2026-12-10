"""Record a real coding-agent session on 720.code-exec as a trace (format v0.1).

Same harness as agentic/record.py (Ivan's "minimal loop"): the model decides, our
deployed function runs the tools for real, every LLM turn and tool call is written to
the trace. Only the tool set and the prompt differ: instead of web-fetch, the model
gets the coding tools of 720.code-exec (install_deps, run_tests, list_files, grep,
read_file, apply_patch, lint) and the task "the tests fail, fix the bug".

Every tool call is one invocation of 720.code-exec in per-step session mode: the
workspace (repo with the planted bug) is saved to storage after a call that changes
it and loaded by the next one, so the model works on one continuous repository.

LLM: any OpenAI-compatible chat completions API, configured like record.py with the
environment variables LLM_BASE_URL, LLM_API_KEY and LLM_MODEL. --mock replays the
benchmark's hand-written session instead, to test the loop without an API key.

Run it against a local deployment (it reads out_benchmark.json in the current directory),
e.g. from ~/serverless-benchmark with the run script, which starts storage and the function:
  DRIVER=agentic/record_code_exec.py ./run-sebs-local.sh 720.code-exec large 3   # 3 recordings
  RECORD_ARGS=--mock DRIVER=agentic/record_code_exec.py ./run-sebs-local.sh 720.code-exec test 1
Arguments: <runs> <benchmark> [--mock] [--out-dir D] [--max-turns N]; extra arguments can also
come from the environment variable RECORD_ARGS. Traces and raw transcripts go to --out-dir
(default ../recordings, outside the repository).
"""
import argparse
import concurrent.futures
import datetime
import json
import os
import sys
import time
import urllib.request

MAX_TURNS = 30
READ_ONLY = {"run_tests", "list_files", "grep", "read_file", "lint"}


def _tool(name, description, properties=None, required=None):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties or {}, "required": required or []}}}


TOOLS = [
    _tool("install_deps", "Install the project's test and lint dependencies (pytest, ruff). "
                          "Needed once before run_tests or lint."),
    _tool("run_tests", "Run the test suite with pytest and return its output."),
    _tool("list_files", "List the files of the repository, or of one directory in it.",
          {"path": {"type": "string", "description": "Directory relative to the repository root. Default '.'."}}),
    _tool("grep", "Search all Python files of the repository for a regular expression. "
                  "Returns matching lines as path:line: text.",
          {"pattern": {"type": "string", "description": "Python regular expression."}}, ["pattern"]),
    _tool("read_file", "Read a file with line numbers. Long files are shown in parts; "
                       "use start_line to read further.",
          {"path": {"type": "string", "description": "Path relative to the repository root."},
           "start_line": {"type": "integer", "description": "First line to show (1-based)."},
           "max_lines": {"type": "integer", "description": "Number of lines to show (at most 400)."}},
          ["path"]),
    _tool("apply_patch", "Replace a piece of text in a file. The old text must occur exactly once "
                         "in the file; include enough surrounding lines to make it unique.",
          {"path": {"type": "string", "description": "Path relative to the repository root."},
           "old": {"type": "string", "description": "Exact text to replace."},
           "new": {"type": "string", "description": "Replacement text."}},
          ["path", "old", "new"]),
    _tool("lint", "Run the ruff linter on the repository and return the issues."),
]

SYSTEM_PROMPT = (
    "You are a software engineering agent working in a Python repository. You can only act "
    "through the tools. Dependencies are not installed yet. Fix bugs in the library code only: "
    "never edit the tests, and keep the change as small as possible. When all tests pass, run the "
    "linter once to check that you did not add new issues (do not fix issues that were already "
    "there), then reply with one sentence describing the fix.")

TASK = "The test suite of the repository {repo} fails. Find the bug and fix it."


def post_json(url, payload, headers=None, timeout=600):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


class OpenAICompatibleLLM:
    def __init__(self):
        self.base_url = os.environ["LLM_BASE_URL"].rstrip("/")
        self.api_key = os.environ["LLM_API_KEY"]
        self.model = os.environ["LLM_MODEL"]

    def chat(self, messages):
        return post_json(f"{self.base_url}/chat/completions",
                         {"model": self.model, "messages": messages, "tools": TOOLS},
                         headers={"Authorization": f"Bearer {self.api_key}"})


class MockLLM:
    """Replays the benchmark's hand-written session: one model turn per block of tool steps."""
    model = "mock"

    def __init__(self, payload_trace):
        self.turns, block = [], []
        for step in payload_trace:
            if step["type"] == "llm":
                if block:
                    self.turns.append(block)
                block = []
            else:
                block.append((step["tool"], step["args"]))
        if block:
            self.turns.append(block)
        self.i = 0

    def chat(self, messages):
        time.sleep(0.2)
        calls = self.turns[self.i] if self.i < len(self.turns) else []
        self.i += 1
        message = {"role": "assistant", "content": None if calls else "Fixed the planted bug."}
        if calls:
            message["tool_calls"] = [
                {"id": f"call_{self.i}_{k}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(args)}}
                for k, (name, args) in enumerate(calls)]
        return {"choices": [{"message": message}],
                "usage": {"prompt_tokens": 800 * self.i, "completion_tokens": 50}}


def expect_from(name, got, output):
    """What the replay must reproduce for this step (see matches() in function.py)."""
    if "error" in got:
        return {}
    if name in ("install_deps", "run_command"):
        return {"exit_code": got["exit_code"]}
    if name == "run_tests":
        return {k: got[k] for k in ("exit_code", "passed", "failed")}
    if name == "grep":
        return {"files": got["files"]}
    if name == "list_files":
        return {"count": got["count"]}
    if name == "apply_patch":
        return {"applied": got["applied"]}
    if name == "lint":
        return {"issues": got["issues"]}
    if name == "read_file":
        # First non-empty shown line, without the line-number column.
        for line in output.splitlines():
            text = line[7:] if len(line) > 7 and line[:5].strip().isdigit() else ""
            if text.strip():
                return {"contains": text.strip()}
    return {}


class Workspace:
    """Calls 720.code-exec once per tool call, passing the saved workspace along."""

    def __init__(self, url, payload, session_id):
        self.url, self.payload, self.session_id = url, payload, session_id
        self.key, self.calls = None, 0

    def call(self, name, args):
        event = dict(self.payload, trace=[{"type": "tool", "tool": name, "args": args}],
                     return_output=True,
                     session={"id": f"{self.session_id}-{self.calls}", "load": self.key, "save": "changed"})
        self.calls += 1
        t0 = time.perf_counter()
        out = post_json(f"http://{self.url}/", event)["result"]
        wall = time.perf_counter() - t0
        result = out["result"]
        self.key = result["session"]["key"]
        step = result["steps"][0]
        return step, wall


def record_one(llm, ws, repo, max_turns, log):
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": TASK.format(repo=repo)}]
    steps, group, tests_passed, answer = [], 0, None, None
    for _ in range(max_turns):
        t0 = time.perf_counter()
        response = llm.chat(messages)
        latency = time.perf_counter() - t0
        usage = response.get("usage", {})
        steps.append({"id": len(steps) + 1, "type": "llm", "latency_s": round(latency, 3),
                      "input_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens")})
        message = response["choices"][0]["message"]
        messages.append(message)
        calls = message.get("tool_calls") or []
        turn = sum(s["type"] == "llm" for s in steps)
        log(f"  turn {turn:2}: {latency:5.2f}s  "
            + (", ".join(c["function"]["name"] for c in calls) or f"answer: {(message.get('content') or '')[:100]}"))
        if not calls:
            answer = message.get("content")
            break

        group += 1
        parsed = []
        for c in calls:
            try:
                args = json.loads(c["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {"_unparsed": c["function"]["arguments"]}
            parsed.append((c["id"], c["function"]["name"], args))
        # Parallel calls share the workspace: run them concurrently only if none changes it.
        # Only calls that really ran in parallel are marked as a `group` in the trace, so a
        # replay never runs e.g. install_deps and run_tests at the same time.
        parallel = len(parsed) > 1 and all(name in READ_ONLY for _, name, _ in parsed)
        if parallel:
            with concurrent.futures.ThreadPoolExecutor() as pool:
                results = list(pool.map(lambda p: ws.call(p[1], p[2]), parsed))
        else:
            results = [ws.call(name, args) for _, name, args in parsed]

        for (call_id, name, args), (step, wall) in zip(parsed, results):
            got, output = step.get("got", {}), step.get("output", "")
            rec = {"id": len(steps) + 1, "type": "tool", "tool": "code-exec", "session": "ws",
                   "args": {"repo": repo, "op": name, **args}, "expect": expect_from(name, got, output)}
            if parallel:
                rec["group"] = group
            if "error" in step:
                rec["error"] = step["error"]
            if name == "run_tests" and "error" not in step:
                tests_passed = got.get("exit_code") == 0
            steps.append(rec)
            log(f"           {name:12} {wall:6.2f}s  {step['summary'][:80]}")
            messages.append({"role": "tool", "tool_call_id": call_id, "content": output})
    return steps, messages, tests_passed, answer


def verify(url, payload, steps):
    """Replay the recorded steps in one call (LLM waits scaled to 0) and check every expect."""
    inner = []
    for s in steps:
        if s["type"] == "llm":
            inner.append({"type": "llm", "latency_s": s["latency_s"]})
        elif "error" not in s:
            args = {k: v for k, v in s["args"].items() if k not in ("op", "repo")}
            inner.append({"type": "tool", "tool": s["args"]["op"], "args": args, "expect": s["expect"]})
    out = post_json(f"http://{url}/", dict(payload, trace=inner, llm_scale=0))["result"]["result"]
    bad = [f"{st['tool']}: {st['summary']}" for st in out["steps"]
           if st["type"] == "tool" and not st["matches_recording"]]
    return bad, out["final_tests_passed"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", type=int)
    ap.add_argument("bench")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--out-dir", default="../recordings")
    ap.add_argument("--max-turns", type=int, default=MAX_TURNS)
    a = ap.parse_args(sys.argv[1:] + os.environ.get("RECORD_ARGS", "").split())

    cfg = json.load(open("out_benchmark.json"))
    url, payload = cfg["functions"][0]["url"], cfg["inputs"][0]
    repo, size = payload["repo"], payload.get("size")
    task = payload.get("task", "easy")
    tag = "" if task == "easy" else f"-{task}"
    os.makedirs(a.out_dir, exist_ok=True)
    llm_model = "mock" if a.mock else os.environ.get("LLM_MODEL", "?")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")

    for r in range(1, a.runs + 1):
        llm = MockLLM(payload["trace"]) if a.mock else OpenAICompatibleLLM()
        trace_id = f"code-exec-{repo}{tag}-{'mock' if a.mock else 'rec'}-{stamp}-r{r:02d}"
        print(f"\n=== {trace_id} (model {llm_model})")
        ws = Workspace(url, payload, trace_id)
        steps, messages, tests_passed, answer = record_one(llm, ws, repo, a.max_turns, print)
        bad, replay_passed = verify(url, payload, steps)
        n_llm = sum(s["type"] == "llm" for s in steps)
        trace = {
            "version": "0.1",
            "trace_id": trace_id,
            "task": TASK.format(repo=repo),
            "source": {"kind": "synthetic" if a.mock else "recorded", "model": llm_model,
                       "agent": "minimal-loop", "tools": "720.code-exec",
                       "recorded_at": datetime.date.today().isoformat()},
            "outcome": {"tests_pass_at_end": tests_passed, "finished": answer is not None,
                        "answer": answer, "llm_turns": n_llm, "tool_calls": len(steps) - n_llm,
                        "input_tokens": sum(s.get("input_tokens") or 0 for s in steps if s["type"] == "llm"),
                        "output_tokens": sum(s.get("output_tokens") or 0 for s in steps if s["type"] == "llm"),
                        "replay_matches": not bad},
            "size": size,
            "task_variant": task,
            "steps": steps,
        }
        path = os.path.join(a.out_dir, f"{trace_id}.json")
        json.dump(trace, open(path, "w"), indent=2)
        json.dump(messages, open(path.replace(".json", ".transcript.json"), "w"), indent=2)
        print(f"wrote {path}: {n_llm} llm turns, {len(steps) - n_llm} tool calls, "
              f"tests pass at end: {tests_passed}, replay check: {'OK' if not bad else bad}")


if __name__ == "__main__":
    main()
