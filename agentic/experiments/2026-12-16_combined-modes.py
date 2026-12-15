"""E9: one-call vs per-step on the combined sessions of E8 (see 2026-12-16_combined-modes.md)

Replays every combined trace in both session modes, 3 repetitions, modes alternating and the
starting mode alternating per repetition, and applies the team metric: one-call is also billed
for the final model turn after the last tool call (its function cannot know the session is over).

Usage (from the repository root, with 710.web-fetch and 720.code-exec deployed):
  python3 agentic/experiments/2026-12-16_combined-modes.py <out_dir> <endpoints...>
"""
import glob
import json
import os
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTIC = os.path.dirname(HERE)
TRACES = sorted(glob.glob(os.path.join(AGENTIC, "traces", "combined-tomli-r0[0-9].json")))
MODES = ["one-call", "per-step"]
REPEAT = 3


def final_turn_wait(trace):
    """Model wait after the last tool call (the final answer)."""
    steps = trace["steps"]
    last_tool = max(i for i, s in enumerate(steps) if s["type"] == "tool")
    return sum(s["latency_s"] for s in steps[last_tool + 1:] if s["type"] == "llm")


def counted_turns(trace):
    """Model turns from the first tool call to the final answer (team definition)."""
    steps = trace["steps"]
    first_tool = min(i for i, s in enumerate(steps) if s["type"] == "tool")
    return sum(1 for s in steps[first_tool:] if s["type"] == "llm")


def span_wait(trace):
    """Model waits from the first tool call to the final answer (billed to one-call)."""
    steps = trace["steps"]
    first_tool = min(i for i, s in enumerate(steps) if s["type"] == "tool")
    return sum(s["latency_s"] for s in steps[first_tool:] if s["type"] == "llm")


def main():
    out_dir, endpoints = sys.argv[1], sys.argv[2:]
    os.makedirs(out_dir, exist_ok=True)
    rows = []
    for t_i, path in enumerate(TRACES):
        trace = json.load(open(path))
        name = os.path.splitext(os.path.basename(path))[0]
        final = final_turn_wait(trace)
        for rep in range(REPEAT):
            order = MODES if (rep + t_i) % 2 == 0 else MODES[::-1]
            for mode in order:
                out = os.path.join(out_dir, f"{name}-{mode}-rep{rep}.json")
                subprocess.run([sys.executable, os.path.join(AGENTIC, "replay.py"), path, *endpoints,
                                "--session-mode", mode, "--out", out], check=True, stdout=subprocess.DEVNULL)
                r = json.load(open(out))
                run = r["runs"][0]
                calls = [x for x in r["steps"] if x["type"] in ("tool", "session")]
                billed = run["billed_s"] + (final if mode == "one-call" else 0.0)
                row = {"trace": name, "mode": mode, "rep": rep, "billed_s": billed,
                       "billed_measured_s": run["billed_s"], "final_turn_s": final,
                       "total_s": run["total_s"], "invocations": len(calls),
                       "cold_calls": sum(1 for x in calls if x.get("is_cold")),
                       "diverged": sum(1 for x in calls if x.get("diverged")),
                       "counted_turns": counted_turns(trace), "span_wait_s": span_wait(trace)}
                rows.append(row)
                print(f"{name} {mode:8} rep {rep}: billed {billed:6.2f}s  end-to-end {row['total_s']:6.2f}s  "
                      f"calls {row['invocations']:2}  cold {row['cold_calls']}  diverged {row['diverged']}", flush=True)
                json.dump(rows, open(os.path.join(out_dir, "summary.json"), "w"), indent=1)

    print()
    for name in sorted({r["trace"] for r in rows}):
        m = {mode: statistics.median(r["billed_s"] for r in rows if r["trace"] == name and r["mode"] == mode)
             for mode in MODES}
        e = {mode: statistics.median(r["total_s"] for r in rows if r["trace"] == name and r["mode"] == mode)
             for mode in MODES}
        first = next(r for r in rows if r["trace"] == name)
        turns, waits = first["counted_turns"], first["span_wait_s"]
        # one-call billed = its tool work + the span waits; break-even when the waits equal per-step's
        # extra cost over that tool work, spread over the counted turns
        breakeven = (m["per-step"] - (m["one-call"] - waits)) / turns
        print(f"{name}: billed one-call {m['one-call']:6.2f}s  per-step {m['per-step']:5.2f}s  "
              f"ratio {m['one-call'] / m['per-step']:5.2f}x  end-to-end +{(e['per-step'] / e['one-call'] - 1) * 100:4.1f}%  "
              f"break-even {breakeven:.3f}s/turn ({turns} turns, waits {waits:.1f}s)")


if __name__ == "__main__":
    main()
