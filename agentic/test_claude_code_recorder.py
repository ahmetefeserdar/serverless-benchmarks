"""Offline test of the Claude Code recording path, without Claude Code and without a model.

Run as a DRIVER of run-sebs-local.sh (needs the 720 function running):
  DRIVER=agentic/test_claude_code_recorder.py ./run-sebs-local.sh 720.code-exec large 1

1. MCP server: handshake, tools/list and real tool calls through mcp_code_exec.py.
2. Built-in mode: a synthetic Claude Code stream (Bash/Grep/Read/Edit calls with absolute
   paths, a pytest subset, a denied call) is translated, expect is filled by replay, and the
   replay check must pass with the tests passing at the end.
3. MCP mode: the same for a synthetic stream of mcp__codeexec__* calls.
"""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from record_claude_code import build_steps, fill_expect  # noqa: E402

cfg = json.load(open("out_benchmark.json"))
url, payload = cfg["functions"][0]["url"], cfg["inputs"][0]
repo = payload["repo"]
patch = next(s for s in payload["trace"] if s["type"] == "tool" and s["tool"] == "apply_patch")["args"]
grep = next(s for s in payload["trace"] if s["type"] == "tool" and s["tool"] == "grep")["args"]["pattern"]
failures = 0


def check(name, ok, detail=""):
    global failures
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


# ---- 1. MCP server ----
with tempfile.TemporaryDirectory() as d:
    pp = os.path.join(d, "payload.json")
    json.dump(payload, open(pp, "w"))
    log = os.path.join(d, "calls.jsonl")
    reqs = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "install_deps", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "run_tests", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "read_file", "arguments": {"path": "../../etc/passwd"}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "nope", "arguments": {}}},
    ]
    p = subprocess.run([sys.executable, "agentic/mcp_code_exec.py", url, pp, log, "mcptest"],
                       input="\n".join(json.dumps(r) for r in reqs) + "\n", capture_output=True, text=True, timeout=300)
    resp = {r["id"]: r for r in map(json.loads, p.stdout.splitlines())}
    check("mcp initialize", resp[1]["result"]["serverInfo"]["name"] == "code-exec")
    names = [t["name"] for t in resp[2]["result"]["tools"]]
    check("mcp tools/list", len(names) == 7, str(names))
    check("mcp install_deps", not resp[3]["result"]["isError"], resp[3]["result"]["content"][0]["text"][:60])
    txt = resp[4]["result"]["content"][0]["text"]
    check("mcp run_tests shows failures", "failed" in txt and "FAILURES" in txt, txt.strip().splitlines()[-1])
    check("mcp path outside repo refused", resp[5]["result"]["isError"], resp[5]["result"]["content"][0]["text"][:70])
    check("mcp unknown tool", resp[6]["result"]["isError"])
    check("mcp call log", len(open(log).read().splitlines()) == 4)

# ---- 2. built-in mode, synthetic stream ----
R = "/tmp/fake-run/workspace/repo"
bug_file = patch["path"]


def asst(mid, *blocks, t=0.0):
    return (t, {"type": "assistant", "message": {"id": mid, "content": list(blocks),
                                                 "usage": {"input_tokens": 100, "output_tokens": 20}}})


def use(uid, name, inp):
    return {"type": "tool_use", "id": uid, "name": name, "input": inp}


def res(t, *pairs):
    return (t, {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": u, "content": c, "is_error": e} for u, c, e in pairs]}})


events = [
    asst("m1", {"type": "text", "text": "Let me install and run the tests."},
         use("u1", "Bash", {"command": "pip install --no-index --find-links ../wheels pytest ruff"}), t=1.0),
    res(3.0, ("u1", "ok", False)),
    asst("m2", use("u2", "Bash", {"command": f"cd {R} && python -m pytest -q"}), t=4.5),
    res(6.0, ("u2", "1 failed", False)),
    asst("m3", use("u3", "Grep", {"pattern": grep}), use("u4", "Read", {"file_path": f"{R}/{bug_file}"}),
         use("u9", "TodoWrite", {"todos": []}), t=8.0),
    res(8.5, ("u3", "..", False), ("u4", "..", False), ("u9", "ok", False)),
    asst("m4", use("u5", "Bash", {"command": "curl https://example.com"}), t=10.0),
    res(10.1, ("u5", "Permission denied", True)),
    asst("m5", use("u6", "Edit", {"file_path": f"{R}/{bug_file}", "old_string": patch["old"], "new_string": patch["new"]}), t=12.0),
    res(12.2, ("u6", "ok", False)),
    asst("m6", use("u7", "Bash", {"command": "python -m pytest -q tests"}),
         use("u8", "Bash", {"command": "ruff check ."}), t=15.0),
    res(17.0, ("u7", "passed", False), ("u8", "ok", False)),
    asst("m7", {"type": "text", "text": "Fixed."}, t=18.0),
]
steps, _ = build_steps(events, 0.0, "builtin", repo, R)
ops = [s["args"]["op"] for s in steps if s["type"] == "tool"]
check("builtin translation", ops == ["install_deps", "run_tests", "grep", "read_file", "run_command",
                                     "apply_patch", "run_tests", "lint"], str(ops))
lat = [s["latency_s"] for s in steps if s["type"] == "llm"]
check("builtin llm latencies", lat == [1.0, 1.5, 2.0, 1.5, 1.9, 2.8, 1.0], str(lat))
check("builtin denied call kept as error", any("error" in s for s in steps))
groups = [s.get("group") for s in steps if s["type"] == "tool"]
check("builtin groups only for read-only calls in one response", groups
      == [None, None, 1, 1, None, None, 2, 2], str(groups))
first, bad = fill_expect(url, payload, steps)
check("builtin replay check", not bad, str(bad))
check("builtin tests pass at end", first.get("final_tests_passed") is True)

# ---- 3. MCP mode, synthetic stream ----
P = "mcp__codeexec__"
events = [
    asst("a", use("1", P + "install_deps", {}), t=1.0), res(2.0, ("1", "ok", False)),
    asst("b", use("2", P + "run_tests", {}), t=3.0), res(4.0, ("2", "1 failed", False)),
    asst("c", use("3", P + "grep", {"pattern": grep}), use("4", P + "list_files", {"path": "."}), t=5.0),
    res(5.5, ("3", "..", False), ("4", "..", False)),
    asst("d", use("5", P + "apply_patch", patch), t=7.0), res(7.2, ("5", "ok", False)),
    asst("e", use("6", P + "run_tests", {}), t=8.0), res(9.0, ("6", "ok", False)),
    asst("f", {"type": "text", "text": "done"}, t=10.0),
]
steps, _ = build_steps(events, 0.0, "mcp", repo, None)
first, bad = fill_expect(url, payload, steps)
check("mcp translation", [s["args"]["op"] for s in steps if s["type"] == "tool"]
      == ["install_deps", "run_tests", "grep", "list_files", "apply_patch", "run_tests"])
check("mcp replay check", not bad, str(bad))
check("mcp tests pass at end", first.get("final_tests_passed") is True)

print(f"\n{failures} failure(s)")
sys.exit(1 if failures else 0)
