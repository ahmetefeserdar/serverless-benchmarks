"""E7: cost of moving state between calls (see 2026-12-10_handoff.md)

Runs 740.pipeline as produce -> consume for every size and hand-off mode
(inline, storage) and records how much of each pipeline is work and how much
is hand-off. Modes alternate per repetition (D10).

Local (start the function first with `sebs local start 740.pipeline test out_740.pipeline.json ...`):
  python3 agentic/experiments/2026-12-10_handoff.py --platform local --endpoints out_740.pipeline.json

GCP (deploys 740.pipeline with `sebs benchmark deploy`, 512 MB). Credentials are never in the
repository: they come from the environment, e.g. through a wrapper outside the repo (Ivan) or
GOOGLE_APPLICATION_CREDENTIALS pointing at a key file outside the repo:
  SEBS_CMD="<wrapper> sebs" python3 agentic/experiments/2026-12-10_handoff.py --platform gcp

Quick check before a full run:  add  --repeat 1 --sizes 10240,1048576

As a driver for Ahmet's run-sebs-gcp.sh (deploys, runs, always deletes the function):
  VENV=venv MEMORY=512 SEBS_REPO=~/serverless-benchmarks \
    DRIVER=agentic/experiments/2026-12-10_handoff.py bash run-sebs-gcp.sh 740.pipeline test 10
  (the script passes "<n> <benchmark>" and sets ENDPOINTS and PLATFORM; n becomes --repeat)

Raw outputs go to experiments/private/2026-12-10_handoff/<platform>/ (git-ignored:
the GCP endpoints file holds the public function address, D12). summary.json
there contains no addresses and can be copied to data/2026-12-10_handoff/.
"""
import argparse
import json
import os
import platform as pyplatform
import shlex
import shutil
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
AGENTIC = os.path.dirname(HERE)
sys.path.insert(0, AGENTIC)
from replay import load_deployment, make_event  # noqa: E402

CONFIG = os.path.join(AGENTIC, "configs", "gcp.json")
SIZES = [10_240, 102_400, 307_200, 1_048_576, 3_145_728, 10_485_760, 20_971_520]
MODES = ["inline", "storage"]
MEMORY_MB = 512
# SeBS command: $SEBS_CMD, else `sebs` from the active virtual environment, else .venv/bin/sebs
SEBS = shlex.split(os.environ.get("SEBS_CMD") or shutil.which("sebs") or ".venv/bin/sebs")


def deploy(out_dir, endpoints):
    cmd = SEBS + ["benchmark", "deploy", "740.pipeline", "test", endpoints, "--config", CONFIG,
                  "--deployment", "gcp", "--output-dir", out_dir, "--memory", str(MEMORY_MB),
           "--update-storage"]  # Ahmet: otherwise inputs are uploaded only once
    subprocess.run(cmd, check=True)


def power():
    # Linux laptops (as in E3-E5) or macOS (pmset)
    base = "/sys/class/power_supply"
    if os.path.isdir(base):
        try:
            return {n: open(os.path.join(base, n, "status")).read().strip() for n in sorted(os.listdir(base))
                    if os.path.exists(os.path.join(base, n, "status"))}
        except OSError:
            return {}
    if pyplatform.system() == "Darwin":
        try:
            out = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=5).stdout
            return {"pmset": out.strip().splitlines()[0] if out.strip() else ""}
        except (OSError, subprocess.SubprocessError):
            return {}
    return {}


def call(url, event):
    """One timed invocation. Returns (response or None, wall seconds, request bytes, response bytes, error)."""
    body = json.dumps(event).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            raw = resp.read()
        wall = time.perf_counter() - t0
        return json.loads(raw), wall, len(body), len(raw), None
    except urllib.error.HTTPError as e:
        return None, time.perf_counter() - t0, len(body), 0, f"HTTP {e.code}"
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        reason = getattr(e, "reason", e)
        if isinstance(reason, (BrokenPipeError, ConnectionResetError)):
            # The server closed the connection while the request was still being sent:
            # it refused the body (seen locally for inline payloads well above the 413 limit).
            return None, time.perf_counter() - t0, len(body), 0, "rejected: request too large (connection closed)"
        return None, time.perf_counter() - t0, len(body), 0, f"{type(e).__name__}: {e}"


def call_row(out, wall, req_bytes, resp_bytes, err):
    row = {"wall_s": wall, "request_bytes": req_bytes, "response_bytes": resp_bytes, "error": err}
    if out is None:
        return row
    m = out["result"].get("measurement", {})
    row.update({
        "is_cold": out.get("is_cold"),
        "container_id": out.get("container_id"),
        # On GCP begin/end wrap the handler; locally they only wrap the import (see replay.py).
        "server_s": float(out["end"]) - float(out["begin"]) if out.get("begin") and out.get("end") else None,
        "compute_s": m.get("compute_time", 0) / 1e6,
        "upload_s": m.get("upload_time", 0) / 1e6,
        "download_s": m.get("download_time", 0) / 1e6,
    })
    return row


def pipeline(url, defaults, mode, size, seed):
    produce_event = make_event(defaults, {"step": "produce", "mode": mode, "size_bytes": size, "seed": seed})
    out, wall, rq, rs, err = call(url, produce_event)
    produce = call_row(out, wall, rq, rs, err)
    row = {"mode": mode, "size_bytes": size, "produce": produce, "consume": None, "ok": False, "error": err}
    if out is None:
        return row
    result = out["result"]["result"]
    consume_event = make_event(defaults, {"step": "consume", "inputs": [result]})
    out2, wall2, rq2, rs2, err2 = call(url, consume_event)
    consume = call_row(out2, wall2, rq2, rs2, err2)
    row["consume"] = consume
    if out2 is None:
        row["error"] = f"consume: {err2}"
        return row
    checks_ok = out2["result"]["result"].get("all_checksums_ok")
    work = produce["compute_s"] + consume["compute_s"]
    billed = produce["wall_s"] + consume["wall_s"]
    row.update({
        "ok": bool(checks_ok), "error": None if checks_ok else "checksum mismatch",
        "billed_s": billed, "work_s": work, "storage_s": produce["upload_s"] + consume["download_s"],
        "handoff_s": billed - work,
        "any_cold": bool(produce.get("is_cold") or consume.get("is_cold")),
    })
    return row


def fmt_size(b):
    return f"{b / 1048576:.0f} MB" if b >= 1048576 else f"{b / 1024:.0f} KB"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--platform", choices=["local", "gcp"], default=os.environ.get("PLATFORM"))
    ap.add_argument("--endpoints", help="endpoints file (`sebs local start` / `sebs benchmark deploy` output); "
                                        "on GCP, omit it to deploy first")
    ap.add_argument("--repeat", type=int)
    ap.add_argument("--sizes", help="comma-separated sizes in bytes (default: 10 KB ... 20 MB)")
    ap.add_argument("--warmup", type=int, default=2)
    # Also runnable as a driver of run-sebs-gcp.sh: "<n> <benchmark>" + ENDPOINTS/PLATFORM in the environment
    args, extra = ap.parse_known_args()
    if args.platform is None:
        ap.error("--platform is required (or set PLATFORM)")
    if args.endpoints is None and os.environ.get("ENDPOINTS"):
        args.endpoints = os.environ["ENDPOINTS"]
    if args.repeat is None:
        args.repeat = int(extra[0]) if extra and extra[0].isdigit() else 10

    out_dir = os.path.join(HERE, "private", "2026-12-10_handoff", args.platform)
    os.makedirs(out_dir, exist_ok=True)
    endpoints = args.endpoints
    if endpoints is None:
        if args.platform != "gcp":
            ap.error("--endpoints is required for --platform local")
        endpoints = os.path.join(out_dir, "out_740.gcp.json")
        deploy(out_dir, endpoints)
    sizes = [int(s) for s in args.sizes.split(",")] if args.sizes else SIZES

    tools = load_deployment(endpoints)
    url, defaults = tools["pipeline"]

    for w in range(args.warmup):
        r = pipeline(url, defaults, "storage", 10_240, seed=1000 + w)
        print(f"warm-up {w}: ok={r['ok']} cold={r['produce'].get('is_cold')} error={r['error']}", flush=True)

    rows = []
    summary_path = os.path.join(out_dir, "summary.json")
    for rep in range(args.repeat):
        order = MODES if rep % 2 == 0 else MODES[::-1]
        state = power()
        for size in sizes:
            for mode in order:
                r = pipeline(url, defaults, mode, size, seed=rep)
                r.update({"rep": rep, "power": state})
                rows.append(r)
                if r["ok"]:
                    print(f"rep {rep} {fmt_size(size):>6} {mode:7}: billed {r['billed_s']:6.3f}s  work {r['work_s']:6.3f}s  "
                          f"storage {r['storage_s']:6.3f}s  hand-off {r['handoff_s']:6.3f}s"
                          f"{'  (cold)' if r['any_cold'] else ''}", flush=True)
                else:
                    print(f"rep {rep} {fmt_size(size):>6} {mode:7}: FAILED ({r['error']})", flush=True)
                json.dump({"platform": args.platform, "memory_mb": MEMORY_MB if args.platform == "gcp" else None,
                           "sizes": sizes, "repeat": args.repeat, "rows": rows},
                          open(summary_path, "w"), indent=1)

    print(f"\nmedians over warm, successful pipelines ({args.platform})")
    print(f"{'size':>7} | {'inline hand-off':>15} | {'storage hand-off':>16} | failures (inline/storage)")
    for size in sizes:
        cells = []
        fails = []
        for mode in MODES:
            sel = [r for r in rows if r["mode"] == mode and r["size_bytes"] == size]
            ok = [r["handoff_s"] for r in sel if r["ok"] and not r["any_cold"]]
            cells.append(f"{statistics.median(ok):.3f}s (n={len(ok)})" if ok else "-")
            fails.append(str(sum(1 for r in sel if not r["ok"])))
        print(f"{fmt_size(size):>7} | {cells[0]:>15} | {cells[1]:>16} | {'/'.join(fails)}")
    print(f"\nwrote {summary_path}")
    if args.platform == "gcp":
        print("Remember to delete the function after the run (D12).")


if __name__ == "__main__":
    main()
