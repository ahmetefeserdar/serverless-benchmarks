"""
Compare how to invoke the 720.code-exec function for recorded agent sessions.

For every recorded trace that matches the deployed input (same repository and task), each
session is replayed in these modes:

  session      the whole session in ONE invocation; the function waits through the model's
               turns, so those waits are billed
  reply        one invocation per model reply (all tool calls of that reply together);
               the repo is loaded at the start and saved at the end of each call if it changed
  step         one invocation per tool call (same save/load as reply)
  step-cold    like step, but every call starts in a new container (installed deps are
               reinstalled from the wheels in storage on every call): the worst case

Model waits are not slept by default: the function runs with llm_scale=0 and the recorded waits
are added afterwards. A wait is idle time, so the billed result is the same, and a 6-minute
session replays in seconds. What that does not capture: a warm container being reclaimed during
a long wait. With SLEEP_WAITS=1 the client really waits the recorded time before each call of the
split modes, so on a cloud platform idle instances may be shut down as in real use (`cold_calls`
counts calls that started a new instance). `session` stays computed: its waits would only be
billed sleep inside one call.

  billed_s   time the function is billed: sum of invocation durations (+ waits in `session`)
  e2e_s      what the agent sees: invocation durations + model waits (same for all modes,
             except the extra load/save time of the split modes)
  cost       estimated with the price model below, per session

Run:  DRIVER=agentic/compare_invocation_modes.py ./run-sebs-local.sh 720.code-exec <size> <repeats>
      (CODE_EXEC_TASK=hard for the hard task). Results go to ../results/.
      On GCP: ../run-sebs-gcp.sh with the same DRIVER (sets ENDPOINTS and RESULTS).
"""
import glob
import json
import os
import statistics
import sys
import time
import urllib.request

# Price model (AWS Lambda x86 and S3 standard list prices, us-east-1). GCP is in the same range;
# only the relative numbers matter here.
MEMORY_GB = 0.5                  # 512 MB, as on GCP (see DECISIONS.md D13)
PRICE_GB_S = 0.0000166667        # per GB-second
PRICE_CALL = 0.20 / 1e6          # per invocation
PRICE_PUT = 0.005 / 1000         # per storage write (session save)
PRICE_GET = 0.0004 / 1000        # per storage read (session load, deps restore)

repeats = int(sys.argv[1]) if len(sys.argv) > 1 else 1
cfg = json.load(open(os.environ.get("ENDPOINTS", "out_benchmark.json")))
url, base = cfg["functions"][0]["url"], cfg["inputs"][0]
task = base.get("task", "easy")
rec_dir = os.environ.get("RECORDINGS", "../recordings")
out_dir = os.environ.get("RESULTS", "../results")
sleep_waits = os.environ.get("SLEEP_WAITS") == "1"
only = os.environ.get("ONLY")  # optional substring: replay only matching recordings


ENDPOINT = url if url.startswith("http") else f"http://{url}/"  # cloud: full https URL; local: host:port


def call(event):
    """-> (benchmark output, client round-trip in s, whether the call started a new instance)."""
    req = urllib.request.Request(ENDPOINT, data=json.dumps(event).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    r = json.loads(urllib.request.urlopen(req, timeout=900).read())
    return r["result"], time.perf_counter() - t0, bool(r.get("is_cold"))


def to_function_steps(trace):
    """Recorded trace steps -> the function's trace format (failed tool calls are dropped:
    they never did any work on the workspace)."""
    steps = []
    for s in trace["steps"]:
        if s["type"] == "llm":
            steps.append({"type": "llm", "latency_s": s["latency_s"]})
        elif "error" not in s:
            args = {k: v for k, v in s["args"].items() if k not in ("op", "repo")}
            steps.append({"type": "tool", "tool": s["args"]["op"], "args": args, "expect": s.get("expect", {})})
    return steps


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
        return {"calls": 1, "billed_s": rtt + waits, "e2e_s": rtt + waits, "waits_s": waits,
                "load_s": (m["download_ms"] + m["extract_ms"]) / 1e3, "save_s": 0.0,
                "tools_s": sum(t["wall_ms"] for t in m["tools"].values()) / 1e3,
                "saves": 0, "loads": 1, "deps_misses": 0, "cold_calls": int(cold),
                "matches": all(s.get("matches_recording", True) for s in res["steps"]),
                "tests_pass_at_end": res["final_tests_passed"]}
    key, billed, load, save, tools, saves, loads, misses, ok, passed = None, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, True, None
    colds, slept = 0, 0.0
    groups = chunks(steps, "step" if mode.startswith("step") else "reply")
    for i, (wait, group) in enumerate(groups):
        if sleep_waits and wait:
            time.sleep(wait)  # the agent waits for the model; the platform may stop the idle instance
            slept += wait
        event = dict(base, trace=group, llm_scale=0,
                     session={"id": f"{sid}-{i}", "load": key, "save": "changed", "state": "repo",
                              "drop_deps_cache": mode == "step-cold"})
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
    return {"calls": len(groups), "billed_s": billed, "e2e_s": (time.perf_counter() - t0) - slept + waits,
            "waits_s": waits, "load_s": load, "save_s": save, "tools_s": tools,
            "saves": saves, "loads": loads, "deps_misses": misses, "cold_calls": colds,
            "matches": ok, "tests_pass_at_end": passed}


def cost(r):
    return (r["billed_s"] * MEMORY_GB * PRICE_GB_S + r["calls"] * PRICE_CALL
            + r["saves"] * PRICE_PUT + r["loads"] * PRICE_GET)


MODES = ["session", "reply", "step", "step-cold"]
tag = "" if task == "easy" else f"-{task}"
traces = [p for p in sorted(glob.glob(os.path.join(rec_dir, f"code-exec-{base['repo']}{tag}-*.json")))
          if not p.endswith(".transcript.json")
          and json.load(open(p)).get("task_variant", "easy") == task
          and (not only or only in os.path.basename(p))]
if not traces:
    sys.exit(f"No recordings for {base['repo']} task={task} in {rec_dir}")

call(dict(base, trace=[{"type": "tool", "tool": "install_deps", "args": {}}], llm_scale=0))  # warm-up
results = {}
for path in traces:
    trace = json.load(open(path))
    steps = to_function_steps(trace)
    name = os.path.basename(path)[len("code-exec-"):-len(".json")]
    n_llm = sum(s["type"] == "llm" for s in steps)
    runs = {m: [replay(steps, m, f"{name[-24:]}-{m}-{k}") for k in range(repeats)] for m in MODES}
    med = {}
    for m, rs in runs.items():
        med[m] = {k: statistics.median(r[k] for r in rs) for k in rs[0] if not isinstance(rs[0][k], bool)
                  and rs[0][k] is not None}
        med[m]["matches"] = all(r["matches"] for r in rs)
        med[m]["tests_pass_at_end"] = rs[0]["tests_pass_at_end"]
        med[m]["cost_usd"] = statistics.median(cost(r) for r in rs)
    s, st = med["session"], med["step"]
    # Model wait per turn at which `step` and `session` are billed the same:
    # session = (its own time) + waits, step = its total time.
    breakeven = (st["billed_s"] - (s["billed_s"] - s["waits_s"])) / n_llm if n_llm else None
    results[name] = {"llm_turns": n_llm, "tool_calls": sum(s_["type"] == "tool" for s_ in steps),
                     "replies_with_tools": len(chunks(steps, "reply")),
                     "median_wait_s": statistics.median(x["latency_s"] for x in steps if x["type"] == "llm"),
                     "harness": trace["source"].get("agent", "minimal-loop") + (
                         f" ({trace['source']['tools']})" if "claude" in trace["source"].get("agent", "") else ""),
                     "breakeven_wait_per_turn_s": breakeven, "modes": med, "runs": runs}
    print(f"\n{name}: {n_llm} turns, {results[name]['tool_calls']} tool calls, "
          f"{results[name]['replies_with_tools']} replies with tools, waits {s['waits_s']:.1f}s, "
          f"break-even wait/turn {breakeven:.2f}s")
    print(f"  {'mode':10} {'calls':>5} {'billed_s':>9} {'e2e_s':>8} {'load_s':>7} {'save_s':>7} {'tools_s':>7}"
          f" {'cost_usd':>10} ok")
    for m in MODES:
        r = med[m]
        print(f"  {m:10} {r['calls']:5.0f} {r['billed_s']:9.2f} {r['e2e_s']:8.2f} {r['load_s']:7.2f} {r['save_s']:7.2f}"
              f" {r['tools_s']:7.2f} {r['cost_usd']:10.7f} {'PASS' if r['matches'] else 'DIVERGED'}"
              f" tests={r['tests_pass_at_end']} cold={r['cold_calls']:.0f}", flush=True)

os.makedirs(out_dir, exist_ok=True)
path = os.path.join(out_dir, f"modes-recorded-{base['repo']}{tag}.json")
json.dump({"input": {k: v for k, v in base.items() if k != "trace"}, "repeats": repeats,
           "sleep_waits": sleep_waits, "platform": os.environ.get("PLATFORM", "local"),
           "function": {k: v for k, v in cfg["functions"][0].items() if k != "url"},
           "price_model": {"memory_gb": MEMORY_GB, "gb_s": PRICE_GB_S, "call": PRICE_CALL,
                           "put": PRICE_PUT, "get": PRICE_GET},
           "traces": results}, open(path, "w"), indent=1)
print(f"\nwrote {path}")
