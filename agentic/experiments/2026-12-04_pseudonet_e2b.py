"""E2b: how much does network delay change an agent run? (see 2026-12-04_pseudonet.md)

Replays 5 Muse traces with recorded LLM waits, once with pseudonet at d = 0 ms
and once at d = 200 ms, and stores each replay's output.

Usage (from the repository root, with 710.web-fetch deployed locally):
  python3 agentic/experiments/2026-12-04_pseudonet_e2b.py out_benchmark.json
"""
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTIC = os.path.dirname(HERE)
TRACES = ["muse-webfetch-001"] + [f"muse-webfetch-001-r{i:02}" for i in range(2, 6)]
DELAYS_MS = [0, 200]
HOST, PORT = "172.17.0.1", 8099
OUT = os.path.join(HERE, "data", "2026-12-04_pseudonet")


def main():
    endpoints = sys.argv[1]
    base = f"http://{HOST}:{PORT}"
    summary = []
    for d in DELAYS_MS:
        server = subprocess.Popen([sys.executable, os.path.join(AGENTIC, "pseudonet.py"),
                                   "--host", HOST, "--port", str(PORT), "--delay-ms", str(d),
                                   "--log", os.path.join(OUT, f"e2b-requests-d{d}.csv")])
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/health", timeout=1).read()
                break
            except OSError:
                time.sleep(0.1)
        try:
            for t in TRACES:
                out = os.path.join(OUT, f"e2b-{t}-d{d}.json")
                subprocess.run([sys.executable, os.path.join(AGENTIC, "replay.py"),
                                os.path.join(AGENTIC, "traces", t + ".json"), endpoints,
                                "--pseudonet", base, "--out", out], check=True, stdout=subprocess.DEVNULL)
                run = json.load(open(out))["runs"][0]
                summary.append({"trace": t, "delay_ms": d, **run})
                print(f"d={d:3} {t:22} total {run['total_s']:6.2f}s  tools {run['tool_s']:5.2f}s "
                      f"({run['tool_s'] / run['total_s']:.1%})", flush=True)
        finally:
            server.terminate()
            server.wait()

    for d in DELAYS_MS:
        share = [r["tool_s"] / r["total_s"] for r in summary if r["delay_ms"] == d]
        print(f"d={d:3}: tool share median {statistics.median(share):.1%} (range {min(share):.1%}-{max(share):.1%})")
    base_total = {r["trace"]: r["total_s"] for r in summary if r["delay_ms"] == 0}
    growth = [r["total_s"] / base_total[r["trace"]] - 1 for r in summary if r["delay_ms"] == 200]
    print(f"end-to-end growth at 200 ms: median {statistics.median(growth):.1%} (range {min(growth):.1%}-{max(growth):.1%})")
    json.dump(summary, open(os.path.join(OUT, "e2b-summary.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
