"""E7 analysis: tables, fitted lines and figure (see 2026-12-10_handoff.md)

Reads the summary.json of each platform that has been run, prints a Markdown
table for the experiment file, fits hand-off = a + b * MB per platform and
mode, and draws hand-off time vs state size with the real state sizes and the
range of real model turns marked.

Usage (repository root):
  python3 agentic/experiments/2026-12-10_handoff_analyze.py            # reads private/ outputs
  python3 agentic/experiments/2026-12-10_handoff_analyze.py --data agentic/experiments/data/2026-12-10_handoff

Writes results.json and handoff.png next to the inputs it read from data/,
or into data/2026-12-10_handoff/ when reading from private/.
"""
import argparse
import json
import os
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
PRIVATE = os.path.join(HERE, "private", "2026-12-10_handoff")
DATA = os.path.join(HERE, "data", "2026-12-10_handoff")
MODES = ["inline", "storage"]
MB = 1048576

# Real persistent states of 720.code-exec, packed like its _pack (measured 2026-12-10)
REAL_STATES = [(0.19, "tomli repo"), (0.36, "click repo"), (11.0, "with tool wheels")]
# Range of real model turns (Muse, E1 and code-exec recordings)
TURN_MIN_S, TURN_MAX_S = 1.0, 7.0
# GCP prices used in the code-exec results (512 MB): GB-s, per call, object PUT/GET
PRICE = {"gb_s": 1.66667e-05, "call": 2e-07, "put": 5e-06, "get": 4e-07}


def load(source):
    runs = {}
    for platform in ("local", "gcp"):
        path = os.path.join(source, platform, "summary.json")
        if not os.path.exists(path):
            path = os.path.join(source, f"summary-{platform}.json")
        if os.path.exists(path):
            runs[platform] = json.load(open(path))
    return runs


def fit(points):
    """Least-squares line y = a + b * x."""
    if len(points) < 2:
        return None
    xs, ys = zip(*points)
    mx, my = statistics.mean(xs), statistics.mean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    b = sum((x - mx) * (y - my) for x, y in points) / sxx
    return {"a": my - b * mx, "b": b}


def size_label(b):
    return f"{b / MB:.0f} MB" if b >= MB else f"{b / 1024:.0f} KB"


def summarize(run):
    rows = run["rows"]
    memory_gb = (run.get("memory_mb") or 512) / 1024
    table = {}
    for size in run["sizes"]:
        for mode in MODES:
            sel = [r for r in rows if r["mode"] == mode and r["size_bytes"] == size]
            warm = [r for r in sel if r["ok"] and not r["any_cold"]]
            cold = [r for r in sel if r["ok"] and r["any_cold"]]
            failed = [r for r in sel if not r["ok"]]
            cell = {"n": len(warm), "cold": len(cold), "failed": len(failed),
                    "errors": sorted({r["error"] for r in failed if r["error"]})}
            if warm:
                for key in ("handoff_s", "billed_s", "work_s", "storage_s"):
                    vals = [r[key] for r in warm]
                    cell[key] = statistics.median(vals)
                    cell[key + "_range"] = [min(vals), max(vals)]
                ops = (PRICE["put"] + PRICE["get"]) if mode == "storage" else 0.0
                cell["cost_usd"] = cell["billed_s"] * memory_gb * PRICE["gb_s"] + 2 * PRICE["call"] + ops
            table[(size, mode)] = cell
    fits = {}
    for mode in MODES:
        pts = [(size / MB, table[(size, mode)]["handoff_s"]) for size in run["sizes"]
               if "handoff_s" in table[(size, mode)]]
        fits[mode] = fit(pts)
    derived = {}
    fi, fs = fits.get("inline"), fits.get("storage")
    if fi and fs and fi["b"] != fs["b"]:
        x = (fs["a"] - fi["a"]) / (fi["b"] - fs["b"])
        derived["inline_storage_crossover_mb"] = x if x > 0 else None
    if fs and fs["b"] > 0:
        derived["storage_reaches_1s_mb"] = (TURN_MIN_S - fs["a"]) / fs["b"]
    return table, fits, derived


def print_markdown(platform, run, table, fits, derived):
    print(f"\n### {platform}  ({run['repeat']} repetitions; medians of warm, successful pipelines, range in brackets)\n")
    print("| size | inline hand-off | storage hand-off | storage part | work | failed (inline / storage) |")
    print("|---|---|---|---|---|---|")
    for size in run["sizes"]:
        ci, cs = table[(size, "inline")], table[(size, "storage")]

        def h(c):
            if "handoff_s" not in c:
                return "fails: " + ", ".join(c["errors"]) if c["failed"] else "-"
            lo, hi = c["handoff_s_range"]
            return f"{c['handoff_s']:.3f} s ({lo:.3f}–{hi:.3f})"
        storage_part = f"{cs['storage_s']:.3f} s" if "storage_s" in cs else "-"
        work = cs.get("work_s", ci.get("work_s"))
        work = f"{work:.3f} s" if work is not None else "-"
        print(f"| {size_label(size)} | {h(ci)} | {h(cs)} | {storage_part} | {work} | {ci['failed']} / {cs['failed']} |")
    print()
    for mode, f in fits.items():
        if f:
            print(f"- {mode}: hand-off = {f['a']:.3f} s + {f['b']:.3f} s/MB × size")
    if derived.get("inline_storage_crossover_mb") is not None:
        print(f"- inline and storage cross at {derived['inline_storage_crossover_mb']:.2f} MB")
    if derived.get("storage_reaches_1s_mb") is not None:
        print(f"- storage hand-off reaches {TURN_MIN_S:.0f} s (shortest real model turn) at "
              f"{derived['storage_reaches_1s_mb']:.1f} MB of state")
    colds = sum(c["cold"] for c in table.values())
    print(f"- pipelines with a cold call (left out of the medians): {colds}")


def plot(runs_out, path):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("\n(matplotlib not installed: `pip install matplotlib` for the figure)")
        return
    fig, ax = plt.subplots(figsize=(7, 4.2))
    styles = {("gcp", "storage"): ("#1f5fa8", "-", "o"), ("gcp", "inline"): ("#d1495b", "-", "s"),
              ("local", "storage"): ("#1f5fa8", ":", "o"), ("local", "inline"): ("#d1495b", ":", "s")}
    for platform, (run, table) in runs_out.items():
        for mode in MODES:
            pts = [(s / MB, table[(s, mode)]["handoff_s"]) for s in run["sizes"] if "handoff_s" in table[(s, mode)]]
            if not pts:
                continue
            color, ls, marker = styles[(platform, mode)]
            xs, ys = zip(*pts)
            failed = [s for s in run["sizes"] if "handoff_s" not in table[(s, mode)] and table[(s, mode)]["failed"]]
            note = f", fails from {size_label(min(failed))}" if failed else ""
            ax.plot(xs, ys, ls=ls, marker=marker, color=color, label=f"{mode} ({platform}{note})")
    ax.axhspan(TURN_MIN_S, TURN_MAX_S, color="#999999", alpha=0.15, lw=0)
    ax.text(0.011, TURN_MIN_S * 1.1, "one real model turn (1–7 s)", fontsize=8, color="#555555")
    for x, label in REAL_STATES:
        ax.axvline(x, color="#777777", lw=0.8, ls="--")
        ax.text(x * 1.05, 0.03, label, rotation=90, fontsize=7, color="#555555", va="bottom",
                transform=ax.get_xaxis_transform())
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("state handed to the next call (MB)")
    ax.set_ylabel("hand-off time per step (s)")
    ax.set_title("E7: cost of moving state between calls (740.pipeline)")
    ax.legend(fontsize=8, loc="upper left")
    ax.grid(True, which="major", alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=160)
    print(f"\nwrote {path}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", help="directory with <platform>/summary.json or summary-<platform>.json "
                                   "(default: private outputs)")
    args = ap.parse_args()
    source = args.data or PRIVATE
    runs = load(source)
    if not runs:
        raise SystemExit(f"no summary.json found under {source}")
    out_dir = args.data or DATA
    os.makedirs(out_dir, exist_ok=True)

    results, plotted = {}, {}
    for platform, run in runs.items():
        table, fits, derived = summarize(run)
        print_markdown(platform, run, table, fits, derived)
        plotted[platform] = (run, table)
        results[platform] = {"fits": fits, "derived": derived,
                             "table": [{"size_bytes": s, "mode": m, **c} for (s, m), c in table.items()]}
        if not args.data:
            # committed copy: the summaries hold no function addresses (D12)
            json.dump(run, open(os.path.join(out_dir, f"summary-{platform}.json"), "w"), indent=1)
    json.dump(results, open(os.path.join(out_dir, "results.json"), "w"), indent=1)
    print(f"\nwrote {os.path.join(out_dir, 'results.json')}")
    plot(plotted, os.path.join(out_dir, "handoff.png"))


if __name__ == "__main__":
    main()
