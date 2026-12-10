"""
Compare how to invoke the 720.code-exec function for recorded agent sessions.

For every recorded trace that matches the deployed input (same repository and task), each
session is replayed in these modes:

  session      the whole session in ONE invocation; the function waits through the model's
               turns, so those waits are billed
  reply        one invocation per model reply (all tool calls of that reply together);
               the repo is loaded at the start and saved at the end of each call if it changed
  step         one invocation per tool call (same save/load as reply)
  no-reuse     like step, but nothing is reused between calls: installed dependencies are
               reinstalled from storage on every call. A worst-case bound, not a measured cold
               start (real new instances are counted in `cold_calls`)

Model waits are not slept by default: the function runs with llm_scale=0 and the recorded waits
are added afterwards. A wait is idle time, so the billed result is the same, and a 6-minute
session replays in seconds. What that does not capture: a warm container being reclaimed during
a long wait. With SLEEP_WAITS=1 the client really waits the recorded time before each call of the
split modes, so on a cloud platform idle instances may be shut down as in real use (`cold_calls`
counts calls that started a new instance). `session` stays computed: its waits would only be
billed sleep inside one call.

Definitions (agreed in the team, 2026-12-10):
  billed_s   main metric: time the function is billed, the sum of invocation durations as the
             client sees them. In `session` it also contains the model waits from the first tool
             call through the model's final answer: the function only has to start at the first
             tool call, and it can only stop when the model answers without calling a tool (the
             agent cannot know which tool call is the last). Waits before the first tool call are
             not billed. Client-measured, so it includes the network round trip of each call; the
             platform bills only the time inside the function (GCP: rounded up to 100 ms per call).
             Over many calls this makes the split modes look slightly worse (conservative).
  break-even model wait per counted turn at which `step` and `session` are billed the same,
             reported with the number of counted waits (x that number = per session)
  cold_calls calls that started a new instance (the platform's cold start, `is_cold`)
  e2e_s      what the agent sees: invocation durations + all model waits
  cost_usd   secondary, only with the platform's own list prices (PRICES below); none locally

Run:  DRIVER=agentic/compare_invocation_modes.py ./run-sebs-local.sh 720.code-exec <size> <repeats>
      (CODE_EXEC_TASK=hard for the hard task). Results go to ../results/.
      On GCP: ../run-sebs-gcp.sh with the same DRIVER (sets ENDPOINTS and RESULTS).
Re-analyse earlier results with the current definitions, without calling any function:
      REANALYZE=<results.json> RECORDINGS=<traces dir> python agentic/compare_invocation_modes.py

Options (environment):
  RECORDINGS  directory of recorded traces (default ../recordings); by default the traces of the
              deployed input are used (code-exec-<repo>[-<task>]-*.json, same task)
  TRACES      instead: explicit trace files or globs, space-separated (any 720 trace, e.g.
              agentic/traces/code-fix-add.e1-waits.json)
  WAIT_SCALE  multiply every recorded model wait (default 1), for break-even sweeps
  OUT_NAME    results file name (default modes-recorded-<repo>[-<task>][-w<scale>].json)
  ONLY        replay only traces whose file name contains this text
  SLEEP_WAITS=1  really sleep the waits before calls of the split modes (cloud runs)
  PLATFORM    local | gcp | aws: selects the price list (set by run-sebs-gcp.sh)
"""
import glob
import json
import os
import statistics
import sys
import time
import urllib.request

# List prices per platform (USD), for the secondary cost column. Function: 512 MB (0.5 GiB), 1 vCPU.
PRICES = {
    # Cloud Run functions (gen2) with request-based billing, Tier 1 regions incl. europe-west1;
    # Cloud Storage Standard, regional bucket. cloud.google.com/run/pricing and /storage/pricing,
    # read 2026-12-10. Free tier not subtracted.
    "gcp": {"vcpu_s": 0.000024, "gib_s": 0.0000025, "vcpus": 1, "memory_gib": 0.5,
            "call": 0.40 / 1e6, "put": 0.005 / 1000, "get": 0.0004 / 1000},
    # AWS Lambda x86 and S3 Standard, us-east-1 (memory-only pricing: vcpus 0).
    "aws": {"vcpu_s": 0.0, "gib_s": 0.0000166667, "vcpus": 0, "memory_gib": 0.5,
            "call": 0.20 / 1e6, "put": 0.005 / 1000, "get": 0.0004 / 1000},
}
MODES = ["session", "reply", "step", "no-reuse"]
OLD_NAMES = {"step-cold": "no-reuse"}  # mode names in results written before 2026-12-10

rec_dir = os.environ.get("RECORDINGS", "../recordings")
reanalyze = os.environ.get("REANALYZE")


def call(event):
    """-> (benchmark output, client round-trip in s, whether the call started a new instance)."""
    req = urllib.request.Request(ENDPOINT, data=json.dumps(event).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    r = json.loads(urllib.request.urlopen(req, timeout=900).read())
    return r["result"], time.perf_counter() - t0, bool(r.get("is_cold"))


def to_function_steps(trace, wait_scale=1.0):
    """Recorded trace steps -> the function's trace format (failed tool calls are dropped:
    they never did any work on the workspace). Model waits are multiplied by wait_scale."""
    steps = []
    for s in trace["steps"]:
        if s["type"] == "llm":
            steps.append({"type": "llm", "latency_s": s["latency_s"] * wait_scale})
        elif "error" not in s:
            args = {k: v for k, v in s["args"].items() if k not in ("op", "repo")}
            steps.append({"type": "tool", "tool": s["args"]["op"], "args": args, "expect": s.get("expect", {})})
    return steps


def billed_waits(steps):
    """Model waits billed when the whole session is one invocation: those from the first tool
    call through the model's final answer. -> (seconds, number of waits)"""
    first = next((i for i, s in enumerate(steps) if s["type"] == "tool"), len(steps))
    waits = [s["latency_s"] for s in steps[first:] if s["type"] == "llm"]
    return sum(waits), len(waits)


def chunks(steps, per):
    """Tool steps grouped into invocations: one per tool call or one per run of tool calls
    between two model turns (= one model reply). -> [(model wait before the call in s, steps)]"""
    out, cur, wait = [], [], 0.0
    for s in steps:
        if s["type"] == "llm":
            if cur:
                out.append((wait, cur))
                wait = 0.0
            cur = []
            wait += s["latency_s"]
        elif per == "step":
            out.append((wait, [s]))
            wait = 0.0
        else:
            cur.append(s)
    if cur:
        out.append((wait, cur))
    return out


def replay(steps, mode, sid):
    waits = sum(s["latency_s"] for s in steps if s["type"] == "llm")
    t0 = time.perf_counter()
    if mode == "session":
        out, rtt, cold = call(dict(base, trace=steps, llm_scale=0))
        res, m = out["result"], out["measurement"]
        return {"calls": 1, "own_s": rtt, "billed_s": rtt + billed_waits(steps)[0], "e2e_s": rtt + waits,
                "waits_s": waits,
                "load_s": (m["download_ms"] + m["extract_ms"]) / 1e3, "save_s": 0.0,
                "tools_s": sum(t["wall_ms"] for t in m["tools"].values()) / 1e3,
                "saves": 0, "loads": 1, "deps_misses": 0, "cold_calls": int(cold),
                "matches": all(s.get("matches_recording", True) for s in res["steps"]),
                "tests_pass_at_end": res["final_tests_passed"]}
    key, billed, load, save, tools, saves, loads, misses, ok, passed = None, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, True, None
    colds, slept = 0, 0.0
    groups = chunks(steps, "reply" if mode == "reply" else "step")
    for i, (wait, group) in enumerate(groups):
        if sleep_waits and wait:
            time.sleep(wait)  # the agent waits for the model; the platform may stop the idle instance
            slept += wait
        event = dict(base, trace=group, llm_scale=0,
                     session={"id": f"{sid}-{i}", "load": key, "save": "changed", "state": "repo",
                              "drop_deps_cache": mode == "no-reuse"})
        out, rtt, cold = call(event)
        colds += cold
        res, m = out["result"], out["measurement"]
        key = res["session"]["key"]
        billed += rtt
        loads += 1 + (m.get("deps_cache") == "miss")
        misses += m.get("deps_cache") == "miss"
        saves += bool(res["session"]["saved"])
        load += (m["download_ms"] + m["extract_ms"] + m["deps_restore_ms"]) / 1e3
        save += (m["save_ms"] + m["upload_ms"]) / 1e3
        tools += sum(t["wall_ms"] for t in m["tools"].values()) / 1e3
        ok = ok and all(s.get("matches_recording", True) for s in res["steps"])
        if res["final_tests_passed"] is not None:
            passed = res["final_tests_passed"]
    return {"calls": len(groups), "own_s": billed, "billed_s": billed,
            "e2e_s": (time.perf_counter() - t0) - slept + waits,
            "waits_s": waits, "load_s": load, "save_s": save, "tools_s": tools,
            "saves": saves, "loads": loads, "deps_misses": misses, "cold_calls": colds,
            "matches": ok, "tests_pass_at_end": passed}


def cost(r, platform):
    p = PRICES.get(platform)
    if not p:
        return None  # local: no price list
    per_s = p["vcpus"] * p["vcpu_s"] + p["memory_gib"] * p["gib_s"]
    return r["billed_s"] * per_s + r["calls"] * p["call"] + r["saves"] * p["put"] + r["loads"] * p["get"]


def summarize(steps, trace, runs, platform):
    """Medians per mode, break-even and session facts from the raw runs of one trace."""
    n_llm = sum(s["type"] == "llm" for s in steps)
    bw, n_bw = billed_waits(steps)
    med = {}
    for m, rs in runs.items():
        med[m] = {k: statistics.median(r[k] for r in rs) for k in rs[0]
                  if not isinstance(rs[0][k], bool) and rs[0][k] is not None}
        med[m]["matches"] = all(r["matches"] for r in rs)
        med[m]["tests_pass_at_end"] = rs[0]["tests_pass_at_end"]
        costs = [cost(r, platform) for r in rs]
        med[m]["cost_usd"] = statistics.median(costs) if None not in costs else None
    s, st = med["session"], med["step"]
    # Wait per counted turn at which step and session are billed the same:
    # session = its own time + counted waits, step = its total time.
    breakeven = (st["billed_s"] - s["own_s"]) / n_bw if n_bw else None
    agent = trace["source"].get("agent") or trace["source"].get("kind", "minimal-loop")
    return {"llm_turns": n_llm, "tool_calls": sum(s_["type"] == "tool" for s_ in steps),
            "replies_with_tools": len(chunks(steps, "reply")),
            "median_wait_s": statistics.median(x["latency_s"] for x in steps if x["type"] == "llm"),
            "billed_waits_s": bw, "billed_waits_n": n_bw,
            "harness": agent + (f" ({trace['source']['tools']})" if "claude" in agent else ""),
            "breakeven_wait_per_turn_s": breakeven,
            "breakeven_wait_per_session_s": breakeven * n_bw if breakeven is not None else None,
            "modes": med, "runs": runs}


def report(name, r):
    be = r["breakeven_wait_per_turn_s"]
    print(f"\n{name}: {r['llm_turns']} turns, {r['tool_calls']} tool calls, {r['replies_with_tools']} replies"
          f" with tools; billed waits {r['billed_waits_s']:.1f}s over {r['billed_waits_n']} turns;"
          f" break-even {be:.2f}s/turn = {r['breakeven_wait_per_session_s']:.1f}s/session")
    print(f"  {'mode':9} {'calls':>5} {'billed_s':>9} {'e2e_s':>8} {'load_s':>7} {'save_s':>7} {'tools_s':>7}"
          f" {'cost_usd':>10} ok")
    for m in MODES:
        x = r["modes"][m]
        c = f"{x['cost_usd']:10.7f}" if x.get("cost_usd") is not None else f"{'-':>10}"
        print(f"  {m:9} {x['calls']:5.0f} {x['billed_s']:9.2f} {x['e2e_s']:8.2f} {x['load_s']:7.2f}"
              f" {x['save_s']:7.2f} {x['tools_s']:7.2f} {c} {'PASS' if x['matches'] else 'DIVERGED'}"
              f" tests={x['tests_pass_at_end']} cold={x.get('cold_calls', '-')}", flush=True)


def load_trace(name, path=None):
    for p in [path, os.path.join(rec_dir, f"code-exec-{name}.json"), os.path.join(rec_dir, f"{name}.json")]:
        if p and os.path.exists(p):
            return json.load(open(p))
    sys.exit(f"Trace {name} not found (set RECORDINGS)")


def trace_name(path):
    name = os.path.basename(path)[:-len(".json")]
    return name[len("code-exec-"):] if name.startswith("code-exec-") else name


if reanalyze:
    # Recompute an earlier results file with the current definitions. Only the session mode's
    # billed time depends on which waits are counted; the replays' own times are kept.
    old = json.load(open(reanalyze))
    platform = old.get("platform", "local")
    for name, r in old["traces"].items():
        trace = load_trace(name, r.get("trace_file"))
        steps = to_function_steps(trace, old.get("wait_scale", 1.0))
        runs = {OLD_NAMES.get(m, m): rs for m, rs in r["runs"].items()}
        for x in runs["session"]:
            x.setdefault("own_s", x["billed_s"] - x["waits_s"])
            x["billed_s"] = x["own_s"] + billed_waits(steps)[0]
        for m in MODES[1:]:
            for x in runs[m]:
                x.setdefault("own_s", x["billed_s"])
        old["traces"][name] = summarize(steps, trace, runs, platform)
        report(name, old["traces"][name])
    old.pop("price_model", None)
    old["prices"] = PRICES.get(platform)
    old["definitions"] = "2026-12-10 (see module docstring)"
    out = os.environ.get("OUT", reanalyze)
    json.dump(old, open(out, "w"), indent=1)
    print(f"\nwrote {out}")
    sys.exit(0)

repeats = int(sys.argv[1]) if len(sys.argv) > 1 else 1
cfg = json.load(open(os.environ.get("ENDPOINTS", "out_benchmark.json")))
url, base = cfg["functions"][0]["url"], cfg["inputs"][0]
task = base.get("task", "easy")
out_dir = os.environ.get("RESULTS", "../results")
sleep_waits = os.environ.get("SLEEP_WAITS") == "1"
only = os.environ.get("ONLY")  # optional substring: replay only matching recordings
platform = os.environ.get("PLATFORM", "local")
wait_scale = float(os.environ.get("WAIT_SCALE", "1"))
ENDPOINT = url if url.startswith("http") else f"http://{url}/"  # cloud: full https URL; local: host:port

tag = "" if task == "easy" else f"-{task}"
if os.environ.get("TRACES"):
    traces = sorted(p for g in os.environ["TRACES"].split() for p in glob.glob(g))
else:
    traces = [p for p in sorted(glob.glob(os.path.join(rec_dir, f"code-exec-{base['repo']}{tag}-*.json")))
              if json.load(open(p)).get("task_variant", "easy") == task]
traces = [p for p in traces if not p.endswith(".transcript.json") and (not only or only in os.path.basename(p))]
if not traces:
    sys.exit(f"No traces for {base['repo']} task={task} (RECORDINGS={rec_dir}, TRACES={os.environ.get('TRACES')})")

call(dict(base, trace=[{"type": "tool", "tool": "install_deps", "args": {}}], llm_scale=0))  # warm-up
results = {}
for path in traces:
    trace = json.load(open(path))
    steps = to_function_steps(trace, wait_scale)
    name = trace_name(path)
    runs = {m: [replay(steps, m, f"{name[-24:]}-{m}-{k}") for k in range(repeats)] for m in MODES}
    results[name] = dict(summarize(steps, trace, runs, platform), trace_file=os.path.relpath(path))
    report(name, results[name])

os.makedirs(out_dir, exist_ok=True)
scale_tag = "" if wait_scale == 1 else f"-w{wait_scale:g}"
path = os.path.join(out_dir, os.environ.get("OUT_NAME", f"modes-recorded-{base['repo']}{tag}{scale_tag}.json"))
json.dump({"input": {k: v for k, v in base.items() if k != "trace"}, "repeats": repeats,
           "sleep_waits": sleep_waits, "platform": platform, "wait_scale": wait_scale,
           "function": {k: v for k, v in cfg["functions"][0].items() if k != "url"},
           "prices": PRICES.get(platform), "definitions": "2026-12-10 (see module docstring)",
           "traces": results}, open(path, "w"), indent=1)
print(f"\nwrote {path}")
