"""E11: hybrid replay of the long sessions of E10/E12b and the harness sessions of E13
(see 2026-12-16_long-sessions-modes.md and D16).

Every trace is replayed with --latency-scale 0 (no model waits); the waits are added afterwards:
  one-call billed = measured billed + model waits from the first tool call to the final answer
  per-step billed = measured billed (no function is open while the model thinks)
  end to end      = measured total + all model waits (both modes)
Session traces (code-exec workspace) run in both modes, alternating, REPEAT times. Web-fetch-only
traces (E13) have no session: each fetch is one invocation (per-step); their one-call bill is modelled
as per-step's measured bill (an upper bound of the fetch work) + the waits.

Usage (from the repository root, with 710.web-fetch and 720.code-exec deployed):
  python3 agentic/experiments/2026-12-16_long-sessions-modes.py <out_dir> <repeat> <endpoints...>
  python3 agentic/experiments/2026-12-16_long-sessions-modes.py --check <trace> <out_dir> <endpoints...>
"""
import glob
import json
import os
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTIC = os.path.dirname(HERE)
T = os.path.join(AGENTIC, "traces")
SESSION_TRACES = (sorted(glob.glob(os.path.join(T, "combined-click-hard-r0[0-9].json")))
                  + sorted(glob.glob(os.path.join(T, "combined-click-hard-ember-r0[0-9].json"))))
HARNESS_TRACES = sorted(glob.glob(os.path.join(T, "harness-*-r0[0-9].json")))
MODES = ["one-call", "per-step"]


def waits(trace):
    """(all model waits, waits from the first tool call to the final answer, counted turns)"""
    steps = trace["steps"]
    first_tool = min(i for i, s in enumerate(steps) if s["type"] == "tool")
    llm_all = sum(s["latency_s"] for s in steps if s["type"] == "llm")
    span = [s for s in steps[first_tool:] if s["type"] == "llm"]
    return llm_all, sum(s["latency_s"] for s in span), len(span)


def replay(path, endpoints, mode, scale, out):
    subprocess.run([sys.executable, os.path.join(AGENTIC, "replay.py"), path, *endpoints,
                    "--session-mode", mode, "--latency-scale", str(scale), "--out", out],
                   check=True, stdout=subprocess.DEVNULL)
    r = json.load(open(out))
    calls = [x for x in r["steps"] if x["type"] in ("tool", "session")]
    return r["runs"][0], calls


def row_for(name, mode, rep, run, calls, trace, modelled=False):
    llm_all, span_wait, turns = waits(trace)
    billed = run["billed_s"] + (span_wait if mode == "one-call" else 0.0)
    return {"trace": name, "mode": mode, "rep": rep, "billed_s": billed, "billed_measured_s": run["billed_s"],
            "total_s": run["total_s"] + llm_all, "total_measured_s": run["total_s"],
            "invocations": len(calls), "cold_calls": sum(1 for x in calls if x.get("is_cold")),
            "diverged": sum(1 for x in calls if x.get("diverged")), "counted_turns": turns,
            "span_wait_s": span_wait, "all_waits_s": llm_all, "modelled": modelled}


def main():
    out_dir, repeat, endpoints = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
    os.makedirs(out_dir, exist_ok=True)
    rows = []
    for t_i, path in enumerate(SESSION_TRACES + HARNESS_TRACES):
        trace = json.load(open(path))
        name = os.path.splitext(os.path.basename(path))[0]
        session = any("session" in s for s in trace["steps"])
        for rep in range(repeat):
            order = (MODES if (rep + t_i) % 2 == 0 else MODES[::-1]) if session else ["per-step"]
            for mode in order:
                out = os.path.join(out_dir, f"{name}-{mode}-rep{rep}.json")
                run, calls = replay(path, endpoints, mode, 0, out)
                rows.append(row_for(name, mode, rep, run, calls, trace))
                if not session:  # modelled one-call: same fetch work in one open function + the waits
                    rows.append(row_for(name, "one-call", rep, run, calls, trace, modelled=True))
                r = rows[-1] if session else rows[-2]
                print(f"{name} {mode:8} rep {rep}: billed {r['billed_s']:7.2f}s  measured {r['billed_measured_s']:6.2f}s  "
                      f"calls {r['invocations']:2}  cold {r['cold_calls']}  diverged {r['diverged']}", flush=True)
                json.dump(rows, open(os.path.join(out_dir, "summary.json"), "w"), indent=1)
    report(rows)


def report(rows):
    print()
    for name in sorted({r["trace"] for r in rows}, key=lambda n: [r["trace"] for r in rows].index(n)):
        m = {mode: statistics.median(r["billed_s"] for r in rows if r["trace"] == name and r["mode"] == mode)
             for mode in MODES}
        e = {mode: statistics.median(r["total_s"] for r in rows if r["trace"] == name and r["mode"] == mode)
             for mode in MODES}
        first = next(r for r in rows if r["trace"] == name)
        turns, span_wait = first["counted_turns"], first["span_wait_s"]
        oc_work = m["one-call"] - span_wait
        breakeven = (m["per-step"] - oc_work) / turns
        flag = " (one-call modelled)" if any(r["modelled"] for r in rows if r["trace"] == name) else ""
        print(f"{name}: one-call {m['one-call']:7.2f}s  per-step {m['per-step']:6.2f}s  "
              f"ratio {m['one-call'] / m['per-step']:6.2f}x  end-to-end +{(e['per-step'] / e['one-call'] - 1) * 100:5.1f}%  "
              f"break-even {breakeven:.3f}s/turn ({turns} turns, waits {span_wait:.1f}s){flag}")


def check(path, out_dir, endpoints):
    """Real-time replay (scale 1) of one session in both modes vs its hybrid estimate (scale 0 + waits)."""
    os.makedirs(out_dir, exist_ok=True)
    trace = json.load(open(path))
    name = os.path.splitext(os.path.basename(path))[0]
    for mode in MODES:
        run0, calls0 = replay(path, endpoints, mode, 0, os.path.join(out_dir, f"check-{name}-{mode}-scale0.json"))
        est = row_for(name, mode, 0, run0, calls0, trace)
        run1, _ = replay(path, endpoints, mode, 1, os.path.join(out_dir, f"check-{name}-{mode}-scale1.json"))
        # the real-time one-call replay bills the in-session waits but not the final turn: add it, as E9 does
        steps = trace["steps"]
        last_tool = max(i for i, s in enumerate(steps) if s["type"] == "tool")
        final = sum(s["latency_s"] for s in steps[last_tool + 1:] if s["type"] == "llm")
        real = run1["billed_s"] + (final if mode == "one-call" else 0.0)
        real_total = run1["total_s"]
        print(f"{name} {mode:8}: billed real {real:7.2f}s  hybrid {est['billed_s']:7.2f}s  "
              f"({(est['billed_s'] / real - 1) * 100:+5.1f}%)   end to end real {real_total:7.2f}s  "
              f"hybrid {est['total_s']:7.2f}s ({(est['total_s'] / real_total - 1) * 100:+5.1f}%)", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "--check":
        check(sys.argv[2], sys.argv[3], sys.argv[4:])
    else:
        main()
