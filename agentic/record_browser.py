"""Record a real browser-agent session for 730.browser as a trace (format v0.1).

Same harness as agentic/record.py (Ivan's "minimal loop") and record_code_exec.py: the
model decides, the tools run for real, every LLM turn and tool call goes into the trace.
The model gets a goal ("buy the cheapest headphones"), not the action list of input.py.

One browser stays open for the whole session (one session = one tab, as the function
replays it). The browser runs on this machine, not on the function: while recording, the
next action is only known after the model answers. The actions go through the same
browser_actions.py as the function, so a replay does exactly the same work. The website is
built exactly as input.py uploads it for the benchmark (same files, same shop catalog).

Tools the model sees (modelled on Playwright MCP): navigate, snapshot, click, type, select,
press_key. Each returns the page's accessibility tree afterwards; the model names elements
by role and name as they appear there, e.g. button "Send".

LLM: any OpenAI-compatible chat completions API, via LLM_BASE_URL, LLM_API_KEY, LLM_MODEL
(never in the repository). --mock replays a scripted session of the `test` task instead.

Setup (once):   pip install playwright==1.65.2 && python -m playwright install --only-shell chromium
Run:            python agentic/record_browser.py <size> <runs> [--mock] [--out-dir D] [--max-turns N]
                size = test (contact form) | small (Wikipedia article) | large (shop)
Traces and raw transcripts go to --out-dir (default ../recordings, outside the repository).
Replay them on a deployed function with agentic/replay_browser_session.py.
"""
import argparse
import datetime
import importlib.metadata
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

MAX_TURNS = 30
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BENCH_DIR = os.path.join(REPO, 'benchmarks', '700.agentic', '730.browser')


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench_input = _load('browser_input', os.path.join(BENCH_DIR, 'input.py'))
actions = _load('browser_actions', os.path.join(BENCH_DIR, 'python', 'browser_actions.py'))


def _tool(name, description, properties=None, required=None):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties or {}, "required": required or []}}}


_ELEMENT = {
    "role": {"type": "string", "description": "Role of the element in the snapshot, e.g. button, link, textbox."},
    "name": {"type": "string", "description": "Its name in the snapshot, exactly as shown, e.g. \"Send\"."},
    "index": {"type": "integer", "description": "If several elements have this role and name: which one (0 = first)."},
}

TOOLS = [
    _tool("navigate", "Open a page of the website.",
          {"path": {"type": "string", "description": "Path on the website, e.g. index.html."}}, ["path"]),
    _tool("snapshot", "Read the current page again."),
    _tool("click", "Click an element.", dict(_ELEMENT), ["role", "name"]),
    _tool("type", "Fill a text field (replacing its content).",
          dict(_ELEMENT, text={"type": "string", "description": "Text to enter."},
               submit={"type": "boolean", "description": "Press Enter afterwards."}),
          ["role", "name", "text"]),
    _tool("select", "Choose an option of a dropdown.",
          dict(_ELEMENT, option={"type": "string", "description": "The option's text, as shown."}),
          ["role", "name", "option"]),
    _tool("press_key", "Press a key, e.g. Enter.",
          {"key": {"type": "string", "description": "Key name, e.g. Enter or Tab."}}, ["key"]),
]

SYSTEM_PROMPT = (
    "You are a web agent. You can only act through the browser tools. Every tool returns the "
    "page's accessibility tree; refer to elements by the role and name shown there, e.g. "
    "button \"Send\". If several elements share a role and name, pass index (0 = first). "
    "When the task is done, reply with one sentence that answers it.")

SHOP_CUSTOMER = ('Ada Lovelace', 'ada@example.com', 'Universitaetstrasse 6, 8092 Zurich')

GOALS = {
    'test': "Open the contact form at index.html, send it with the name SeBS, and tell me the reply.",
    'small': "Open the Wikipedia article at index.html and tell me which challenges of serverless "
             "computing it lists.",
    'large': f"In the online shop at index.html, buy {bench_input.SHOP_QUANTITY} of the cheapest "
             f"{bench_input.SHOP_QUERY}. Check out as {SHOP_CUSTOMER[0]}, {SHOP_CUSTOMER[1]}, "
             f"{SHOP_CUSTOMER[2]}. Tell me the order total.",
}


def to_action(name, args):
    """Model tool call -> browser action (browser_actions.run_action). Every action returns a
    snapshot of the page afterwards, like Playwright MCP. None for an unknown tool."""
    element = {k: args[k] for k in ('role', 'name', 'index') if k in args}
    if name == 'navigate':
        # Waits until the page stopped loading, so the shop's catalog is in the snapshot.
        return {'op': 'navigate', 'path': args.get('path', ''), 'wait_until': 'networkidle', 'snapshot': True}
    if name == 'snapshot':
        return {'op': 'snapshot', 'snapshot': True}
    if name == 'click':
        return {'op': 'click', **element, 'snapshot': True}
    if name == 'type':
        action = {'op': 'type', **element, 'text': args.get('text', ''), 'snapshot': True}
        if args.get('submit'):
            action['submit'] = True
        return action
    if name == 'select':
        return {'op': 'select', **element, 'label': args.get('option', ''), 'snapshot': True}
    if name == 'press_key':
        return {'op': 'press', 'key': args.get('key', ''), 'snapshot': True}
    return None


def build_site(size, into):
    """The website of a task, exactly as input.py's generate_input packs it -> (dir, archive name)."""
    site = bench_input.TASKS[size]['site']
    site_dir = os.path.join(into, site)
    shutil.copytree(os.path.join(bench_input.SITES_DIR, site), site_dir)
    if site == 'shop':
        with open(os.path.join(site_dir, 'catalog.json'), 'w') as f:
            json.dump(bench_input.shop_catalog(), f)
    return site_dir, f'{site}.tar.gz'


def task_done(size, answer, page_text):
    """Whether the agent achieved the goal, judged from the final page and its answer."""
    if size == 'test':
        return 'Hello, SeBS!' in page_text
    if size == 'small':
        return 'lock-in' in (answer or '').lower()
    return all(t in page_text for t in bench_input.shop_expected(bench_input.shop_catalog()))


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
    """A scripted session of the `test` task, to try the loop without an API key."""
    model = "mock"
    TURNS = [
        [("navigate", {"path": "index.html"})],
        [("type", {"role": "textbox", "name": "Your name", "text": "SeBS"})],
        [("click", {"role": "button", "name": "Send"})],
    ]

    def __init__(self):
        self.i = 0

    def chat(self, messages):
        time.sleep(0.2)
        calls = self.TURNS[self.i] if self.i < len(self.TURNS) else []
        self.i += 1
        message = {"role": "assistant", "content": None if calls else "The page says: Hello, SeBS!"}
        if calls:
            message["tool_calls"] = [
                {"id": f"call_{self.i}_{k}", "type": "function",
                 "function": {"name": name, "arguments": json.dumps(args)}}
                for k, (name, args) in enumerate(calls)]
        return {"choices": [{"message": message}],
                "usage": {"prompt_tokens": 600 * self.i, "completion_tokens": 30}}


class Tab:
    """One browser tab on the task's website, open for the whole recorded session."""

    def __init__(self, site_dir, max_length, headed=False):
        from playwright.sync_api import sync_playwright
        self.max_length = max_length
        self.server = actions.SiteServer(site_dir)
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(headless=not headed, args=actions.LAUNCH_ARGS)
        self.context = self.browser.new_context(viewport=actions.VIEWPORT)
        self.context.set_default_timeout(actions.ACTION_TIMEOUT_MS)
        self.page = self.context.new_page()

    def run(self, action):
        """-> (ok, text the model reads, seconds)."""
        from playwright.sync_api import Error as PlaywrightError
        t0 = time.perf_counter()
        try:
            output = actions.run_action(self.page, self.server.url, action, self.max_length)
            ok = True
        except (PlaywrightError, KeyError, ValueError) as e:
            output, ok = f"Error: {str(e).splitlines()[0]}", False
        return ok, output, time.perf_counter() - t0

    def text(self):
        return self.page.inner_text('body')

    def close(self):
        self.context.close()
        self.browser.close()
        self.playwright.stop()
        self.server.close()


def record_one(llm, tab, goal, max_turns, log):
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": goal}]
    steps, answer = [], None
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

        # One tab: calls of one reply run one after the other, in the order the model gave them.
        for c in calls:
            name = c["function"]["name"]
            try:
                args = json.loads(c["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = None
            action = to_action(name, args) if isinstance(args, dict) else None
            rec = {"id": len(steps) + 1, "type": "tool", "tool": "browser", "session": "tab"}
            if action is None:
                # Never reached the browser: kept in the trace, skipped by the replay.
                output = f"Error: unknown tool or unreadable arguments: {name}"
                rec.update(args={"op": name}, error=output)
                log(f"           {name:10} rejected")
            else:
                ok, output, wall = tab.run(action)
                rec.update(args=action, expect=actions.output_fingerprint(ok, output))
                log(f"           {name:10} {wall:6.2f}s  {'ok' if ok else output[:80]}")
            steps.append(rec)
            messages.append({"role": "tool", "tool_call_id": c["id"], "content": output})
    return steps, messages, answer


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("size", choices=sorted(GOALS))
    ap.add_argument("runs", type=int)
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--out-dir", default="../recordings")
    ap.add_argument("--max-turns", type=int, default=MAX_TURNS)
    ap.add_argument("--headed", action="store_true", help="show the browser window while recording")
    a = ap.parse_args(sys.argv[1:] + os.environ.get("RECORD_ARGS", "").split())
    if a.mock and a.size != "test":
        sys.exit("--mock only has a scripted session for the `test` task")

    playwright_version = importlib.metadata.version("playwright")
    pinned = open(os.path.join(BENCH_DIR, "python", "requirements.txt")).read().split("==")[1].strip()
    if playwright_version != pinned:
        print(f"WARNING: Playwright {playwright_version} here, {pinned} in the function: "
              "snapshots may differ, and replays would report them as diverged")

    os.makedirs(a.out_dir, exist_ok=True)
    llm_model = "mock" if a.mock else os.environ.get("LLM_MODEL", "?")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    goal = GOALS[a.size]

    with tempfile.TemporaryDirectory() as tmp:
        site_dir, site_archive = build_site(a.size, tmp)
        for r in range(1, a.runs + 1):
            llm = MockLLM() if a.mock else OpenAICompatibleLLM()
            trace_id = f"browser-{a.size}-{'mock' if a.mock else 'rec'}-{stamp}-r{r:02d}"
            print(f"\n=== {trace_id} (model {llm_model})")
            tab = Tab(site_dir, bench_input.MAX_LENGTH, a.headed)
            try:
                steps, messages, answer = record_one(llm, tab, goal, a.max_turns, print)
                done = task_done(a.size, answer, tab.text())
                chromium = tab.browser.version
            finally:
                tab.close()
            n_llm = sum(s["type"] == "llm" for s in steps)
            tools = [s for s in steps if s["type"] == "tool"]
            trace = {
                "version": "0.1",
                "trace_id": trace_id,
                "task": goal,
                "source": {"kind": "synthetic" if a.mock else "recorded", "model": llm_model,
                           "agent": "minimal-loop", "tools": "730.browser",
                           "playwright": playwright_version, "chromium": chromium,
                           "recorded_at": datetime.date.today().isoformat()},
                "outcome": {"task_done": done, "finished": answer is not None, "answer": answer,
                            "llm_turns": n_llm, "tool_calls": len(tools),
                            "failed_actions": sum(not s.get("expect", {}).get("ok", False) for s in tools),
                            "input_tokens": sum(s.get("input_tokens") or 0 for s in steps if s["type"] == "llm"),
                            "output_tokens": sum(s.get("output_tokens") or 0 for s in steps if s["type"] == "llm")},
                "size": a.size,
                "site": site_archive,
                "max_length": bench_input.MAX_LENGTH,
                "steps": steps,
            }
            path = os.path.join(a.out_dir, f"{trace_id}.json")
            json.dump(trace, open(path, "w"), indent=2)
            json.dump(messages, open(path.replace(".json", ".transcript.json"), "w"), indent=2)
            print(f"wrote {path}: {n_llm} llm turns, {len(tools)} tool calls, task done: {done}")


if __name__ == "__main__":
    main()
