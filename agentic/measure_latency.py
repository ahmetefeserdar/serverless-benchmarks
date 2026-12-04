"""Measure the delay of a real web resource, for pseudonet.py delay profiles.

Fetches one URL N times, sequentially with a pause in between, and records the
time to first byte (request sent until response headers received) and the
total download time of each request.

Usage:
  python3 measure_latency.py https://en.wikipedia.org/wiki/Serverless_computing \
      -n 100 --pause 1 --out results/wikipedia-latency.json
"""
import argparse
import datetime
import json
import statistics
import time
import urllib.request

USER_AGENT = "SeBS/1.2 (https://github.com/spcl/serverless-benchmarks) SeBS Benchmark Suite/1.2"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("-n", type=int, default=100)
    parser.add_argument("--pause", type=float, default=1.0, help="seconds between requests")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    ttfb, total, sizes = [], [], []
    for i in range(args.n):
        req = urllib.request.Request(args.url, headers={"User-Agent": USER_AGENT})
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=30) as resp:
            t1 = time.perf_counter()
            body = resp.read()
        t2 = time.perf_counter()
        ttfb.append(round((t1 - t0) * 1000, 3))
        total.append(round((t2 - t0) * 1000, 3))
        sizes.append(len(body))
        if i + 1 < args.n:
            time.sleep(args.pause)

    q = statistics.quantiles(ttfb, n=20)
    print(f"{args.url}: n={args.n} ttfb median {statistics.median(ttfb):.1f} ms, p5 {q[0]:.1f}, "
          f"p95 {q[-1]:.1f}, max {max(ttfb):.1f}; total median {statistics.median(total):.1f} ms")
    json.dump({"url": args.url, "n": args.n, "pause_s": args.pause,
               "measured_at": datetime.datetime.now().isoformat(timespec="seconds"),
               "ttfb_ms": ttfb, "total_ms": total, "bytes": sizes}, open(args.out, "w"), indent=1)
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
