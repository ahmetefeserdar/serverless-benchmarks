"""E4: one-call vs per-step on GCP with forced cold starts (see 2026-12-05_gcp-session-vs-per-step.md)

Deploys 720.code-exec with `sebs benchmark deploy`, then per repetition:
cold one-call -> warm per-step -> cold per-step -> warm one-call, where "cold"
means `sebs benchmark deploy --enforce-cold-start` right before the replay.

The SeBS command prefix comes from the environment (SEBS_CMD, default
".venv/bin/sebs"), so that credentials can be supplied by a wrapper.
Outputs contain the public function address and go to experiments/private/.

Usage (from the repository root):
  SEBS_CMD="<wrapper> sebs" python3 agentic/experiments/2026-12-05_gcp-session-vs-per-step.py
"""
import json
import os
import shlex
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTIC = os.path.dirname(HERE)
OUT = os.path.join(HERE, "private", "2026-12-05_gcp-session-vs-per-step")
TRACE = os.path.join(AGENTIC, "traces", "code-fix-add.e1-waits.json")
CONFIG = os.path.join(AGENTIC, "configs", "gcp.json")
ENDPOINTS = os.path.join(OUT, "out_720.gcp.json")
REPEAT = 3
MEMORY_MB = 512  # 256 MB ran out of memory on GCP (run 1); see the experiment file
ORDER = [("one-call", True), ("per-step", False), ("per-step", True), ("one-call", False)]
SEBS = shlex.split(os.environ.get("SEBS_CMD", ".venv/bin/sebs"))


def deploy(cold):
    cmd = SEBS + ["benchmark", "deploy", "720.code-exec", "large", ENDPOINTS, "--config", CONFIG,
                  "--deployment", "gcp", "--output-dir", OUT, "--memory", str(MEMORY_MB)]
    if cold:
        cmd.append("--enforce-cold-start")
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def power():
    base = "/sys/class/power_supply"
    try:
        return {n: open(os.path.join(base, n, "status")).read().strip() for n in sorted(os.listdir(base))
                if os.path.exists(os.path.join(base, n, "status"))}
    except OSError:
        return {}


def main():
    os.makedirs(OUT, exist_ok=True)
    deploy(cold=False)
    rows = []
    for rep in range(REPEAT):
        for mode, cold in ORDER:
            if cold:
                deploy(cold=True)
            out = os.path.join(OUT, f"rep{rep}-{mode}-{'cold' if cold else 'warm'}.json")
            subprocess.run([sys.executable, os.path.join(AGENTIC, "replay.py"), TRACE, ENDPOINTS,
                            "--session-mode", mode, "--out", out], check=True, stdout=subprocess.DEVNULL)
            r = json.load(open(out))
            run = r["runs"][0]
            calls = [s for s in r["steps"] if s["type"] != "llm"]
            row = {"rep": rep, "mode": mode, "forced_cold": cold, "billed_s": run["tool_s"],
                   "total_s": run["total_s"], "invocations": len(calls),
                   "cold_calls": sum(1 for s in calls if s.get("is_cold")),
                   "first_call_wall_s": calls[0]["wall_s"], "first_call_function_s": calls[0]["function_s"],
                   "power": power()}
            rows.append(row)
            print(f"rep {rep} {mode:8} {'cold' if cold else 'warm'}: billed {row['billed_s']:6.2f}s  "
                  f"end-to-end {row['total_s']:6.2f}s  cold calls {row['cold_calls']}/{row['invocations']}", flush=True)
            json.dump(rows, open(os.path.join(OUT, "summary.json"), "w"), indent=1)

    for mode in ("one-call", "per-step"):
        for cold in (True, False):
            sel = [r for r in rows if r["mode"] == mode and r["forced_cold"] == cold]
            print(f"{mode:8} {'cold' if cold else 'warm'}: billed median {statistics.median(r['billed_s'] for r in sel):6.2f}s  "
                  f"end-to-end median {statistics.median(r['total_s'] for r in sel):6.2f}s")


if __name__ == "__main__":
    main()
