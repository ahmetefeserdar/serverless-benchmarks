"""Record an agent run as a trace (see TRACE_FORMAT.md).

A minimal tool-calling agent loop: the LLM decides, our deployed functions run
the tools for real, and every LLM turn and tool call is written to the trace.

LLM: any OpenAI-compatible chat completions API, configured with
LLM_BASE_URL, LLM_API_KEY and LLM_MODEL. With --mock, a scripted fake LLM is
used instead, so the loop can be tested without an API key.

Pages are fetched live while recording (the LLM must see real content), then
stored as snapshots and the trace is rewritten to reference them, so replays
are reproducible. Restart the function (`sebs local start`) afterwards so the
new snapshots get uploaded to storage.

Combined mode (--code-exec <endpoints of 720.code-exec>): the model also gets the coding tools of
720.code-exec (agentic/record_code_exec.py, one invocation per tool call with the workspace saved
between calls), so one session can look things up on the web and then change code. The code steps
are checked afterwards by replaying them in one call, as record_code_exec.py does.

Usage:
  python3 record.py "<task>" <endpoints.json> <out_trace.json> [--mock]
         [--code-exec <out_720.json>] [--max-turns N]
"""
import concurrent.futures
import datetime
import json
import os
import sys
import time
import urllib.request

import snapshot
from replay import load_deployment, make_event

MAX_TURNS = 10

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web-fetch",
            "description": "Fetch a URL and return its main content as Markdown, truncated to max_length "
                           "characters. Use start_index to read further into a truncated page.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "max_length": {"type": "integer", "default": 5000},
                    "start_index": {"type": "integer", "default": 0},
                },
                "required": ["url"],
            },
        },
    },
]

PLAN_EXECUTE_NOTE = (" This harness gives you ONE round of tool use: request every page you will "
                     "need in your first reply, all at once. After the results arrive you must answer "
                     "without further tool calls.")

SYSTEM_PROMPT = ("You are a research assistant. Never answer from memory: always read the relevant "
                 "Wikipedia pages with the web-fetch tool first (URLs like https://en.wikipedia.org/wiki/Title), "
                 "read further with start_index if a page is truncated and you need more, then answer concisely.")


def post_json(url, payload, headers=None, timeout=120):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)


COMBINED_PROMPT = (
    "You are a software engineering agent working in a Python repository. You can read web pages "
    "with the web-fetch tool (Wikipedia URLs like https://en.wikipedia.org/wiki/Title) and act on the "
    "repository only through the coding tools. Dependencies are not installed yet. Fix bugs in the "
    "library code only: never edit the tests, and keep the change as small as possible. When all tests "
    "pass, run the linter once, then reply with one sentence describing the fix.")


class OpenAICompatibleLLM:
    def __init__(self, tools=None, model=None):
        self.tools = tools or TOOLS
        self.base_url = os.environ["LLM_BASE_URL"].rstrip("/")
        self.api_key = os.environ["LLM_API_KEY"]
        self.model = model or os.environ["LLM_MODEL"]

    def chat(self, messages):
        return post_json(f"{self.base_url}/chat/completions",
                         self.payload(messages),
                         headers={"Authorization": f"Bearer {self.api_key}"})


    def payload(self, messages):
        body = {"model": self.model, "messages": messages}
        if self.tools:  # plan-execute switches tools off for its final turn
            body["tools"] = self.tools
        return body


class MockLLM:
    """Scripted responses in the OpenAI format: two parallel fetches, one follow-up, an answer."""
    model = "mock"

    def __init__(self):
        self.turn = 0

    def chat(self, messages):
        time.sleep(0.3)
        script = [
            [("web-fetch", {"url": "https://en.wikipedia.org/wiki/Serverless_computing"}),
             ("web-fetch", {"url": "https://en.wikipedia.org/wiki/Cloud_computing"})],
            [("web-fetch", {"url": "https://en.wikipedia.org/wiki/Cloud_computing", "start_index": 5000})],
        ]
        calls = script[self.turn] if self.turn < len(script) else []
        self.turn += 1
        message = {"role": "assistant", "content": None if calls else "Serverless is a subset of cloud computing..."}
        if calls:
            message["tool_calls"] = [
                {"id": f"call_{self.turn}_{i}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(args)}}
                for i, (name, args) in enumerate(calls)
            ]
        return {"choices": [{"message": message}],
                "usage": {"prompt_tokens": 500 * self.turn, "completion_tokens": 40}}


def run_tool(tools, name, args):
    # A failing tool returns an error to the model instead of stopping the run,
    # as agent frameworks do (e.g. MCP's isError results).
    url, defaults = tools[name]
    try:
        out = post_json(url, make_event(defaults, args))
        return out["result"]["result"]
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def freeze_pages(steps):
    """Snapshot every page fetched live and point the trace at the snapshots."""
    for step in steps:
        if step["type"] == "tool" and step["tool"] == "web-fetch" and "url" in step["args"] and not step.get("error"):
            args = dict(step["args"])
            args["page"] = snapshot.save(args.pop("url"))
            step["args"] = args


def record(task, endpoints_path, out_path, mock=False, code_exec_path=None, max_turns=MAX_TURNS, model=None,
           harness="react"):
    tools = load_deployment(endpoints_path)
    trace_id = os.path.splitext(os.path.basename(out_path))[0]
    ws = rce = None
    if code_exec_path:
        import record_code_exec as rce
        if mock:
            raise SystemExit("--mock is not supported together with --code-exec")
        ce = json.load(open(code_exec_path))
        ce_url, ce_payload = ce["functions"][0]["url"], ce["inputs"][0]
        repo = ce_payload["repo"]
        ws = rce.Workspace(ce_url, ce_payload, trace_id)
        llm = OpenAICompatibleLLM(TOOLS + rce.TOOLS, model=model)
        system = COMBINED_PROMPT
    else:
        llm = MockLLM() if mock else OpenAICompatibleLLM(model=model)
        system = SYSTEM_PROMPT
        if harness == "plan-execute":
            system = SYSTEM_PROMPT + PLAN_EXECUTE_NOTE
    if harness == "plan-execute" and code_exec_path:
        raise SystemExit("--harness plan-execute is only implemented for web-fetch sessions")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
    steps = []
    group = 0
    answer = None
    tests_passed = None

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
        print(f"  turn {turn:2}: {latency:5.2f}s  "
              + (", ".join(c["function"]["name"] for c in calls) or "answer"))
        if not calls:
            answer = message.get("content")
            break
        if harness == "plan-execute" and group == 1:
            # tools are off after the one planned round; a tool call here breaks the protocol
            print("  plan-execute: tool call after the planned round, stopping")
            break

        group += 1
        parsed = []
        for c in calls:
            try:
                args = json.loads(c["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {"_unparsed": c["function"]["arguments"]}
            parsed.append((c["id"], c["function"]["name"], args))

        def run(call):
            _, name, args = call
            if name == "web-fetch" or ws is None:
                return run_tool(tools, name, args), None
            return ws.call(name, args)

        # Several tool calls in one LLM turn are issued in parallel, as agents do; in combined mode
        # only if none of them changes the workspace (the workspace is passed from call to call).
        read_only = ws is None or all(n == "web-fetch" or n in rce.READ_ONLY for _, n, _ in parsed)
        parallel = len(parsed) > 1 and read_only
        if parallel:
            with concurrent.futures.ThreadPoolExecutor() as pool:
                results = list(pool.map(run, parsed))
        else:
            results = [run(c) for c in parsed]

        for (call_id, name, args), (result, wall) in zip(parsed, results):
            if name == "web-fetch" or ws is None:
                step = {"id": len(steps) + 1, "type": "tool", "tool": name, "args": args}
                if "error" in result:
                    step["error"] = result["error"]
                    print(f"  tool error (returned to model): {name} {args} -> {result['error']}")
                content = json.dumps(result)
            else:
                got, output = result.get("got", {}), result.get("output", "")
                step = {"id": len(steps) + 1, "type": "tool", "tool": "code-exec", "session": "ws",
                        "args": {"repo": repo, "op": name, **args}, "expect": rce.expect_from(name, got, output)}
                if "error" in result:
                    step["error"] = result["error"]
                if name == "run_tests" and "error" not in result:
                    tests_passed = got.get("exit_code") == 0
                content = output
                print(f"           {name:12} {wall:6.2f}s  {result.get('summary', '')[:80]}")
            if parallel:
                step["group"] = group
            steps.append(step)
            messages.append({"role": "tool", "tool_call_id": call_id, "content": content})
        if harness == "plan-execute":
            llm.tools = None  # final turn: the model must answer from what it fetched

    freeze_pages(steps)
    trace = {
        "version": "0.1",
        "trace_id": trace_id,
        "task": task,
        "source": {"kind": "recorded" if not mock else "synthetic", "model": llm.model,
                   "agent": "minimal-loop" if harness == "react" else "plan-execute", "recorded_at": datetime.date.today().isoformat()},
        "steps": steps,
    }
    n_llm = sum(s["type"] == "llm" for s in steps)
    if ws is not None:
        code_steps = [s for s in steps if s["type"] == "llm" or s.get("tool") == "code-exec"]
        bad, _ = rce.verify(ce_url, ce_payload, code_steps)
        trace["source"]["tools"] = "710.web-fetch+720.code-exec"
        trace["size"] = ce_payload.get("size")
        trace["outcome"] = {"tests_pass_at_end": tests_passed, "finished": answer is not None,
                            "llm_turns": n_llm, "tool_calls": len(steps) - n_llm,
                            "web_fetch_calls": sum(s.get("tool") == "web-fetch" for s in steps),
                            "replay_matches": not bad}
        print(f"  code replay check: {'OK' if not bad else bad}; tests pass at end: {tests_passed}")
    json.dump(trace, open(out_path, "w"), indent=2)
    # Raw conversation for debugging only; not needed for replay.
    json.dump(messages, open(out_path.replace(".json", ".transcript.json"), "w"), indent=2)
    print(f"wrote {out_path}: {len(steps)} steps ({n_llm} llm, {len(steps) - n_llm} tool)")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("endpoints")
    ap.add_argument("out")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--code-exec", metavar="ENDPOINTS")
    ap.add_argument("--max-turns", type=int)
    ap.add_argument("--model", help="model name sent to the API (default: $LLM_MODEL)")
    ap.add_argument("--harness", choices=["react", "plan-execute"], default="react",
                    help="react: minimal loop, tools every turn (default); plan-execute: one round of "
                         "tool calls requested up front, then an answer with tools off")
    a = ap.parse_args()
    record(a.task, a.endpoints, a.out, mock=a.mock, code_exec_path=a.code_exec,
           max_turns=a.max_turns or (30 if a.code_exec else MAX_TURNS), model=a.model,
           harness=a.harness)
