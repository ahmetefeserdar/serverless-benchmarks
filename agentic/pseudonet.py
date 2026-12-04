"""Pseudo-internet server for the agentic benchmarks.

Serves the pinned page snapshots (see snapshot.py) at /wiki/<Title> and waits a
configurable delay before each response, so that functions fetch over a real
network connection with controlled, reproducible latency instead of reading
from object storage. Only latency is injected, not bandwidth.

Delay: fixed (--delay-ms) or sampled per request from a JSON file of measured
delays in milliseconds (--delay-file, e.g. written by measure_latency.py),
with a seed for reproducibility. Every request is appended to a CSV log.

Usage:
  python3 pseudonet.py --host 172.17.0.1 --port 8099 --delay-ms 100 --log pseudonet.csv
  python3 pseudonet.py --delay-file results/wikipedia-latency.json --seed 1

Bind to the Docker bridge address (default 172.17.0.1) so that local SeBS
function containers can reach it while it stays invisible to the outside.
"""
import argparse
import csv
import json
import os
import random
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                         "benchmarks-data", "700.agentic", "710.web-fetch", "pages")


class Delay:
    def __init__(self, fixed_ms=0.0, samples_ms=None, seed=None):
        self.fixed_ms = fixed_ms
        self.samples_ms = samples_ms
        self.rng = random.Random(seed)
        self.lock = threading.Lock()

    def next_ms(self):
        if not self.samples_ms:
            return self.fixed_ms
        with self.lock:
            return self.rng.choice(self.samples_ms)


def make_handler(pages_dir, delay, log_writer, log_lock):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            arrived = time.time()
            path = urllib.parse.unquote(urllib.parse.urlparse(self.path).path)
            if path == "/health":
                return self.reply(200, b"ok", "text/plain", arrived, 0.0, path)
            title = path[len("/wiki/"):] if path.startswith("/wiki/") else ""
            file = os.path.join(pages_dir, title + ".html")
            if not title or "/" in title or ".." in title or not os.path.isfile(file):
                return self.reply(404, b"not found", "text/plain", arrived, 0.0, path)
            delay_ms = delay.next_ms()
            time.sleep(delay_ms / 1000.0)
            with open(file, "rb") as f:
                body = f.read()
            self.reply(200, body, "text/html; charset=utf-8", arrived, delay_ms, path)

        def reply(self, status, body, ctype, arrived, delay_ms, path):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Injected-Delay-Ms", f"{delay_ms:.3f}")
            self.end_headers()
            self.wfile.write(body)
            if log_writer:
                with log_lock:
                    log_writer.writerow([f"{arrived:.6f}", self.client_address[0], path, status,
                                         f"{delay_ms:.3f}", len(body)])

        def log_message(self, *args):
            pass

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--host", default="172.17.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--pages", default=PAGES_DIR)
    parser.add_argument("--delay-ms", type=float, default=0.0, help="fixed delay before every response")
    parser.add_argument("--delay-file", help="JSON with a list of delays in ms (or {'ttfb_ms': [...]}); one is sampled per request")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--log", help="append one CSV row per request: time, client, path, status, delay_ms, bytes")
    args = parser.parse_args()

    samples = None
    if args.delay_file:
        data = json.load(open(args.delay_file))
        samples = data["ttfb_ms"] if isinstance(data, dict) else data
    delay = Delay(args.delay_ms, samples, args.seed)

    log_file = log_writer = None
    if args.log:
        new = not os.path.exists(args.log)
        log_file = open(args.log, "a", newline="", buffering=1)
        log_writer = csv.writer(log_file)
        if new:
            log_writer.writerow(["time", "client", "path", "status", "delay_ms", "bytes"])

    server = ThreadingHTTPServer((args.host, args.port), make_handler(args.pages, delay, log_writer, threading.Lock()))
    profile = f"sampled from {args.delay_file} (n={len(samples)}, seed={args.seed})" if samples else f"fixed {args.delay_ms} ms"
    print(f"pseudonet on http://{args.host}:{args.port}/wiki/<Title>, delay {profile}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if log_file:
            log_file.close()


if __name__ == "__main__":
    main()
