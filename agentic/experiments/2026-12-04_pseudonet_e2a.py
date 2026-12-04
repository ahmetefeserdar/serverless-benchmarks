"""E2a: does pseudonet.py add exactly the configured delay? (see 2026-12-04_pseudonet.md)

For each delay d, start pseudonet with --delay-ms d, invoke the deployed
710.web-fetch 21 times on one page through it, drop the first call, and keep
the function's own fetch_time and compute_time.

Usage (from the repository root, with 710.web-fetch deployed locally):
  python3 agentic/experiments/2026-12-04_pseudonet_e2a.py out_benchmark.json
"""
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from replay import call, load_deployment, make_event  # noqa: E402

DELAYS_MS = [0, 10, 50, 100, 200]
CALLS = 21
PAGE = "Serverless_computing"
HOST, PORT = "172.17.0.1", 8099
OUT = os.path.join(HERE, "data", "2026-12-04_pseudonet")


def main():
    url, defaults = load_deployment(sys.argv[1])["web-fetch"]
    base = f"http://{HOST}:{PORT}"
    rows = []
    for d in DELAYS_MS:
        server = subprocess.Popen([sys.executable, os.path.join(os.path.dirname(HERE), "pseudonet.py"),
                                   "--host", HOST, "--port", str(PORT), "--delay-ms", str(d),
                                   "--log", os.path.join(OUT, f"e2a-requests-d{d}.csv")])
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/health", timeout=1).read()
                break
            except OSError:
                time.sleep(0.1)
        try:
            for i in range(CALLS):
                m = call(url, make_event(defaults, {"page": PAGE, "base_url": base}))["result"]["measurement"]
                rows.append({"delay_ms": d, "call": i, "fetch_ms": m["fetch_time"] / 1000,
                             "compute_ms": m["compute_time"] / 1000, "bytes": m["fetch_size"]})
        finally:
            server.terminate()
            server.wait()
        kept = [r for r in rows if r["delay_ms"] == d and r["call"] > 0]
        print(f"d={d:3} ms: fetch median {statistics.median(r['fetch_ms'] for r in kept):7.2f} ms, "
              f"compute median {statistics.median(r['compute_ms'] for r in kept):7.2f} ms")

    kept = [r for r in rows if r["call"] > 0]
    xs = [r["delay_ms"] for r in kept]
    ys = [r["fetch_ms"] for r in kept]
    fit = statistics.linear_regression(xs, ys)
    print(f"fetch_ms = {fit.slope:.4f} * d + {fit.intercept:.2f}")
    json.dump({"page": PAGE, "calls_per_delay": CALLS, "dropped_first": True,
               "slope": fit.slope, "intercept_ms": fit.intercept, "rows": rows},
              open(os.path.join(OUT, "e2a.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
