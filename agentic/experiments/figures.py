"""Figures for the final talk and the report, from the committed experiment data.

All billed times use the team metric (one-call is also billed for the final model turn; see
2026-12-10_reanalysis_shared_metric.py). Colours follow the invocation mode in every figure:
blue = one call per session, orange = one call per tool call.

Usage (needs matplotlib):
  python3 agentic/experiments/figures.py <out_dir>
"""
import json
import os
import statistics
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")

ONE, STEP = "#257de0", "#f47230"          # categorical slots 1 and 2 (validated default palette)
INK, INK2, GRID = "#191919", "#666666", "#e5e5e5"
plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2,
    "ytick.color": INK2, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True, "figure.dpi": 200,
})

# Model waits at latency scale 1 (s): between tool calls, final turn (re-analysis 2026-12-10)
SYNTH = (0.64 + 0.91, 0.30)
E1W = (3.84 + 4.99, 6.23)


def med(rows, **m):
    return statistics.median(r["billed_s"] for r in rows if all(r.get(k) == v for k, v in m.items()))


def load(*parts):
    return json.load(open(os.path.join(DATA, *parts)))


def line_panel(ax, xs, one, step, title, breakeven, extra=None):
    ax.plot(xs, one, color=ONE, lw=2, marker="o", ms=7, mec="white", mew=1.5, zorder=3)
    ax.plot(xs, step, color=STEP, lw=2, marker="o", ms=7, mec="white", mew=1.5, zorder=3)
    ax.text(xs[-1], one[-1], "  one call per session", color=INK, va="center", fontsize=10)
    ax.text(xs[-1], step[-1], "  one call per tool call", color=INK, va="center", fontsize=10)
    ax.axvline(breakeven[0], color=INK2, lw=1, ls="--", zorder=1)
    ax.text(breakeven[0], ax.get_ylim()[1] * 0.97 if extra is None else max(one) * 1.0,
            f" break-even {breakeven[0]:.1f} s\n ({breakeven[1]:.2f} s per turn)",
            color=INK2, va="top", fontsize=9)
    ax.set_title(title, color=INK, fontsize=12, loc="left")
    ax.set_xlabel("model waits from first tool call to final answer (s)")
    ax.set_ylim(bottom=0)
    ax.set_xlim(left=0, right=max(xs) * 1.55)


def fig_breakeven(out_dir):
    """E3 (local) and E5 (GCP): billed time vs model waits, both modes, with E4's churn point."""
    e3 = load("2026-12-04_session-vs-per-step", "summary.json")
    scales = [0, 0.25, 0.5, 1, 2, 4, 8]
    x3 = [(SYNTH[0] + SYNTH[1]) * s for s in scales]
    one3 = [med(e3, point="synthetic", scale=s, mode="one-call") + SYNTH[1] * s for s in scales]
    step3 = [med(e3, point="synthetic", scale=s, mode="per-step") for s in scales]

    e5 = load("2026-12-08_gcp-breakeven", "summary.json")
    s5 = [0, 0.5, 1, 1.5]
    x5 = [(E1W[0] + E1W[1]) * s for s in s5]
    one5 = [med(e5, scale=s, mode="one-call") + E1W[1] * s for s in s5]
    step5 = [med(e5, scale=s, mode="per-step") for s in s5]
    e4 = load("2026-12-05_gcp-session-vs-per-step", "summary.json")
    one4 = med(e4, mode="one-call", forced_cold=False) + E1W[1]
    step4 = med(e4, mode="per-step", forced_cold=False)

    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4.2))
    line_panel(a, x3, one3, step3, "Local (SeBS local backend, E3)", (0.20, 0.07))
    a.set_ylabel("billed time per session (s)")
    line_panel(b, x5, one5, step5, "Google Cloud Functions (E5, E4)", (2.17, 0.72), extra=True)
    xs = (E1W[0] + E1W[1])
    # E4: per tool call while instances churn (one-call barely changes there: one4 ~ E5's point)
    b.plot([xs], [step4], marker="o", ms=9, mfc="white", mec=STEP, mew=2, ls="none", zorder=4)
    b.annotate("per tool call while\ninstances churn (E4)", xy=(xs, step4), xytext=(xs + 1.5, step4 + 4.5),
               color=INK2, fontsize=9, arrowprops={"arrowstyle": "-", "color": INK2, "lw": 0.8})
    b.set_ylim(0, max(one5) * 1.12)
    fig.tight_layout()
    path = os.path.join(out_dir, "breakeven.png")
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    print("wrote", path)


def fig_combined(out_dir):
    """E9: billed time per combined session, both modes, locally and on GCP."""
    fig, axes = plt.subplots(1, 2, figsize=(11, 3.8))
    for ax, where, title in zip(axes, ("local", "gcp"), ("Local", "Google Cloud Functions")):
        rows = load("2026-12-16_combined-modes", where, "summary.json")
        names = sorted({r["trace"] for r in rows})
        one = [med(rows, trace=n, mode="one-call") for n in names]
        step = [med(rows, trace=n, mode="per-step") for n in names]
        xs = range(len(names))
        w = 0.38
        ax.bar([x - w / 2 for x in xs], one, w, color=ONE, edgecolor="white", linewidth=2,
               label="one call per session")
        ax.bar([x + w / 2 for x in xs], step, w, color=STEP, edgecolor="white", linewidth=2,
               label="one call per tool call")
        for x, o, s in zip(xs, one, step):
            ax.text(x, o + max(one) * 0.02, f"{o / s:.1f}×", ha="center", va="bottom", color=INK, fontsize=9)
        ax.set_xticks(list(xs), [n.replace("combined-tomli-", "") for n in names])
        ax.set_title(f"{title}: per tool call is cheaper by", color=INK, fontsize=12, loc="left")
        ax.set_ylim(0, max(one) * 1.15)
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("billed time per session (s)")
    axes[1].legend(frameon=False, loc="upper left", fontsize=9)
    fig.supxlabel("recorded session (web-fetch + code-exec, tomli)", fontsize=10, color=INK)
    fig.tight_layout()
    path = os.path.join(out_dir, "combined.png")
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    print("wrote", path)


if __name__ == "__main__":
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    fig_breakeven(out)
    fig_combined(out)
