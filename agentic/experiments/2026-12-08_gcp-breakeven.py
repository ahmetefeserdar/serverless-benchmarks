"""E5: one-call vs per-step on GCP across model-wait lengths (see 2026-12-08_gcp-breakeven.md)

Deploys 720.code-exec once with `sebs benchmark deploy`, then replays the
E1-waits trace for every latency scale in both modes, 3 repetitions, modes
alternating and the starting mode alternating per repetition. No cold starts
are forced; `is_cold` is recorded per call.

The SeBS command prefix comes from the environment (SEBS_CMD, default
".venv/bin/sebs"). Outputs contain the public function address and go to
experiments/private/.

Usage (from the repository root):
  SEBS_CMD="<wrapper> sebs" python3 agentic/experiments/2026-12-08_gcp-breakeven.py
"""
import json
import os
import shlex
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTIC = os.path.dirname(HERE)
OUT = os.path.join(HERE, "private", "2026-12-08_gcp-breakeven")
TRACE = os.path.join(AGENTIC, "traces", "code-fix-add.e1-waits.json")
CONFIG = os.path.join(AGENTIC, "configs", "gcp.json")
ENDPOINTS = os.path.join(OUT, "out_720.gcp.json")
SCALES = [0, 0.5, 1, 1.5]
IN_SESSION_WAIT_S = 8.83  # LLM waits inside the session at scale 1 (E1 medians, turns 2 and 3)
MODES = ["one-call", "per-step"]
REPEAT = 3
MEMORY_MB = 512
SEBS = shlex.split(os.environ.get("SEBS_CMD", ".venv/bin/sebs"))


def power():
    base = "/sys/class/power_supply"
    try:
        return {n: open(os.path.join(base, n, "status")).read().strip() for n in sorted(os.listdir(base))
                if os.path.exists(os.path.join(base, n, "status"))}
    except OSError:
        return {}


def main():
    os.makedirs(OUT, exist_ok=True)
    subprocess.run(SEBS + ["benchmark", "deploy", "720.code-exec", "large", ENDPOINTS, "--config", CONFIG,
                           "--deployment", "gcp", "--output-dir", OUT, "--memory", str(MEMORY_MB)],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rows = []
    for rep in range(REPEAT):
        for s in SCALES:
            order = MODES if (rep + SCALES.index(s)) % 2 == 0 else MODES[::-1]
            for mode in order:
                out = os.path.join(OUT, f"s{s}-{mode}-rep{rep}.json")
                subprocess.run([sys.executable, os.path.join(AGENTIC, "replay.py"), TRACE, ENDPOINTS,
                                "--latency-scale", str(s), "--session-mode", mode, "--out", out],
                               check=True, stdout=subprocess.DEVNULL)
                r = json.load(open(out))
                run = r["runs"][0]
                calls = [x for x in r["steps"] if x["type"] != "llm"]
                row = {"scale": s, "in_session_wait_s": IN_SESSION_WAIT_S * s, "mode": mode, "rep": rep,
                       "billed_s": run["tool_s"], "total_s": run["total_s"],
                       "cold_calls": sum(1 for x in calls if x.get("is_cold")), "invocations": len(calls),
                       "deps_restore_ms": sum((x.get("measurement") or {}).get("deps_restore_ms") or 0 for x in calls),
                       "power": power()}
                rows.append(row)
                print(f"s={s:<3} {mode:8} rep {rep}: billed {row['billed_s']:6.2f}s  end-to-end {row['total_s']:6.2f}s  "
                      f"cold {row['cold_calls']}/{row['invocations']}  deps_restore {row['deps_restore_ms']:.0f}ms", flush=True)
                json.dump(rows, open(os.path.join(OUT, "summary.json"), "w"), indent=1)

    med = {}
    for mode in MODES:
        for s in SCALES:
            med[mode, s] = statistics.median(r["billed_s"] for r in rows if r["mode"] == mode and r["scale"] == s)
            print(f"{mode:8} s={s:<3}: billed median {med[mode, s]:6.2f}s")
    fits = {m: statistics.linear_regression([IN_SESSION_WAIT_S * s for s in SCALES], [med[m, s] for s in SCALES])
            for m in MODES}
    for m, f in fits.items():
        print(f"{m:8}: billed = {f.slope:.3f} * W + {f.intercept:.2f}")
    a, b = fits["one-call"], fits["per-step"]
    if a.slope != b.slope:
        print(f"break-even W = {(b.intercept - a.intercept) / (a.slope - b.slope):.2f} s of in-session model waits")


if __name__ == "__main__":
    main()
