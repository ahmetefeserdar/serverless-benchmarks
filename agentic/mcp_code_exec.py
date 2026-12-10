"""MCP server (stdio) that gives an agent harness the tools of 720.code-exec.

Used to record Claude Code with *our* tools (agentic/record_claude_code.py, --tools mcp):
every tool call becomes one invocation of the deployed 720.code-exec function in per-step
session mode, exactly as in agentic/record_code_exec.py, so the recorded session replays
1:1 on serverless. Each call is appended to a JSON-lines log with its timing and result.

No dependencies: newline-delimited JSON-RPC 2.0 over stdin/stdout, implementing
initialize, tools/list, tools/call and ping. Calls are handled one at a time, so parallel
calls from the harness never race on the shared workspace.

Usage: python3 mcp_code_exec.py <url> <payload.json> <calls.jsonl> <session-id>
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from record_code_exec import TOOLS, Workspace  # noqa: E402

SERVER_INFO = {"name": "code-exec", "version": "0.1"}


def send(msg):
    sys.stdout.write(json.dumps(msg) + "\n")
    sys.stdout.flush()


def main():
    url, payload_path, log_path, session_id = sys.argv[1:5]
    payload = json.load(open(payload_path))
    ws = Workspace(url, payload, session_id)
    tools = [{"name": t["function"]["name"], "description": t["function"]["description"],
              "inputSchema": t["function"]["parameters"]} for t in TOOLS]
    names = {t["name"] for t in tools}
    log = open(log_path, "a")

    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        method, rid = req.get("method"), req.get("id")
        if rid is None:  # notification (e.g. notifications/initialized)
            continue
        params = req.get("params") or {}
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion", "2024-11-05"),
                      "capabilities": {"tools": {}}, "serverInfo": SERVER_INFO}
        elif method == "tools/list":
            result = {"tools": tools}
        elif method == "ping":
            result = {}
        elif method == "tools/call":
            name, args = params.get("name"), params.get("arguments") or {}
            t0 = time.time()
            if name not in names:
                step, wall = {"error": f"unknown tool {name}", "summary": "unknown tool",
                              "output": f"Error: unknown tool {name}"}, 0.0
            else:
                try:
                    step, wall = ws.call(name, args)
                except Exception as e:  # function unreachable etc.: tell the agent, keep going
                    step, wall = {"error": f"{type(e).__name__}: {e}", "summary": "call failed",
                                  "output": f"Error: {type(e).__name__}: {e}"}, time.time() - t0
            log.write(json.dumps({"t_start": t0, "t_end": time.time(), "name": name, "args": args,
                                  "wall_s": wall, "got": step.get("got"), "error": step.get("error"),
                                  "summary": step.get("summary")}) + "\n")
            log.flush()
            result = {"content": [{"type": "text", "text": step.get("output") or step.get("summary", "")}],
                      "isError": "error" in step}
        else:
            send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"unknown method {method}"}})
            continue
        send({"jsonrpc": "2.0", "id": rid, "result": result})


if __name__ == "__main__":
    main()
