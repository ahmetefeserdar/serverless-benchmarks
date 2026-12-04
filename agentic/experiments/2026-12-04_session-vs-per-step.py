"""E3: one-call vs per-step sessions over model-wait length (see 2026-12-04_session-vs-per-step.md)

Replays the code-exec trace in both session modes for every latency scale, plus
the variant with E1's real model waits, 3 repetitions each (modes alternate per
repetition; machine power/CPU state is logged before every replay), and summarises
billed time (tool_s), end-to-end time (total_s) and the per-step overhead
breakdown from the function's own measurements.

Usage (from the repository root, with 720.code-exec deployed locally):
  python3 agentic/experiments/2026-12-04_session-vs-per-step.py out_720.code-exec.json
"""
import json
import os
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTIC = os.path.dirname(HERE)
OUT = os.path.join(HERE, "data", "2026-12-04_session-vs-per-step")
SCALES = [0, 0.25, 0.5, 1, 2, 4, 8]
MODES = ["one-call", "per-step"]
REPEAT = 3
POINTS = [("synthetic", os.path.join(AGENTIC, "trace_code_fix_add.json"), s) for s in SCALES] + \
         [("e1-waits", os.path.join(AGENTIC, "traces", "code-fix-add.e1-waits.json"), 1)]


def machine_state():
    """Power and CPU state, logged before every replay (run 1 was throttled on battery)."""
    def read(path):
        try:
            return open(path).read().strip()
        except OSError:
            return None
    supplies = "/sys/class/power_supply"
    power = {n: read(os.path.join(supplies, n, "status")) for n in sorted(os.listdir(supplies))} \
        if os.path.isdir(supplies) else {}
    mhz = [float(line.split(":")[1]) for line in open("/proc/cpuinfo") if line.startswith("cpu MHz")]
    return {"power": power, "epp": read("/sys/devices/system/cpu/cpu0/cpufreq/energy_performance_preference"),
            "loadavg_1m": float(open("/proc/loadavg").read().split()[0]),
            "cpu_mhz_avg": round(sum(mhz) / len(mhz)) if mhz else None}


def main():
    endpoints = sys.argv[1]
    os.makedirs(OUT, exist_ok=True)
    summary = []
    for name, trace, s in POINTS:
        runs = {m: [] for m in MODES}
        steps = {m: [] for m in MODES}
        states = []
        # Alternate the modes per repetition so that any drift hits both equally.
        for rep in range(REPEAT):
            for mode in MODES:
                states.append({"rep": rep, "mode": mode, **machine_state()})
                out = os.path.join(OUT, f"{name}-s{s}-{mode}-rep{rep}.json")
                subprocess.run([sys.executable, os.path.join(AGENTIC, "replay.py"), trace, endpoints,
                                "--latency-scale", str(s), "--session-mode", mode, "--out", out],
                               check=True, stdout=subprocess.DEVNULL)
                r = json.load(open(out))
                runs[mode].append(r["runs"][0])
                steps[mode].append([st for st in r["steps"] if st["type"] != "llm"])
        for mode in MODES:
            billed = statistics.median(x["tool_s"] for x in runs[mode])
            total = statistics.median(x["total_s"] for x in runs[mode])
            parts = {key: statistics.median(sum(st.get("measurement", {}).get(key, 0) for st in rep_steps)
                                            for rep_steps in steps[mode])
                     for key in ("download_ms", "extract_ms", "save_ms", "upload_ms", "deps_restore_ms", "llm_wait_ms")}
            summary.append({"point": name, "scale": s, "mode": mode, "billed_s": billed, "total_s": total,
                            "billed_reps": [x["tool_s"] for x in runs[mode]],
                            "total_reps": [x["total_s"] for x in runs[mode]],
                            "machine": [st for st in states if st["mode"] == mode], **parts})
            print(f"{name:9} s={s:<4} {mode:8} billed {billed:6.2f}s  end-to-end {total:6.2f}s  "
                  f"restore {parts['download_ms'] + parts['extract_ms']:6.0f}ms  "
                  f"save {parts['save_ms'] + parts['upload_ms']:5.0f}ms  "
                  f"[{states[-1]['epp']}, load {states[-1]['loadavg_1m']}]", flush=True)
        json.dump(summary, open(os.path.join(OUT, "summary.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
