"""Re-analysis of E3, E4 and E5 with the team's shared metric (2026-12-10).

Shared definitions (agreed in the team on 2026-12-09):
- main metric: billed time;
- one-call is billed for every model wait from the first tool call until the model's
  final answer, because the agent does not know which tool call is its last;
- break-even is given per model turn (counted over the same span), plus the number of turns.

E3-E5 billed one-call only for the waits *between* tool calls (in-session waits), not for
the final model turn after the last tool call. This script adds that final wait to one-call's
billed time. No new runs are needed: E5 measured that one-call's billed time grows by
1.02 s per second of model wait inside the invocation. Per-step is unchanged (its waits
happen on the client).

Code-fix trace: 4 model turns. Turn 1 is before the first tool call (outside the span in
both definitions), turns 2 and 3 are between tool calls, turn 4 is the final answer.
"""
import json
import os
import statistics

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
TURNS_IN_SPAN = 3
WAITS = {  # seconds at latency scale 1: (between tool calls, final turn)
    "synthetic": (0.64 + 0.91, 0.30),
    "e1-waits": (3.84 + 4.99, 6.23),
}


def med(rows, **match):
    sel = [r["billed_s"] for r in rows if all(r.get(k) == v for k, v in match.items())]
    return statistics.median(sel) if sel else None


def report(name, points):
    """points: list of (label, trace, scale, one_call_billed, per_step_billed)."""
    print(f"\n{name}")
    print(f"{'point':<22} {'span wait':>9} {'one-call old':>12} {'one-call new':>12} {'per-step':>9} "
          f"{'ratio old':>9} {'ratio new':>9}")
    out = []
    for label, trace, s, oc, ps in points:
        between, final = WAITS[trace]
        span = (between + final) * s
        oc_new = oc + final * s
        out.append((span, oc_new, ps))
        print(f"{label:<22} {span:8.2f}s {oc:11.2f}s {oc_new:11.2f}s {ps:8.2f}s "
              f"{ps / oc if oc < ps else oc / ps:8.2f}{'o' if oc < ps else 'p'} "
              f"{ps / oc_new if oc_new < ps else oc_new / ps:8.2f}{'o' if oc_new < ps else 'p'}")
    return out


def break_even(out):
    """Fit both modes linearly over the span wait and intersect."""
    xs = [x for x, _, _ in out]
    a = statistics.linear_regression(xs, [y for _, y, _ in out])
    b = statistics.linear_regression(xs, [z for _, _, z in out])
    w = (b.intercept - a.intercept) / (a.slope - b.slope)
    print(f"  one-call = {a.slope:.3f} * W + {a.intercept:.2f};  per-step = {b.slope:.3f} * W + {b.intercept:.2f}")
    print(f"  break-even: {w:.2f} s of waits from the first tool call to the final answer "
          f"= {w / TURNS_IN_SPAN:.2f} s per model turn ({TURNS_IN_SPAN} turns)")


def main():
    # E3 (local, warm), run 2
    e3 = json.load(open(os.path.join(DATA, "2026-12-04_session-vs-per-step", "summary.json")))
    pts = []
    for s in (0, 0.25, 0.5, 1, 2, 4, 8):
        pts.append((f"E3 synthetic s={s}", "synthetic", s,
                    med(e3, point="synthetic", scale=s, mode="one-call"),
                    med(e3, point="synthetic", scale=s, mode="per-step")))
    out = report("E3 local (warm)", pts)
    break_even(out)
    e1 = [(f"E3 E1 waits", "e1-waits", 1, med(e3, point="e1-waits", mode="one-call"),
           med(e3, point="e1-waits", mode="per-step"))]
    report("E3 local, real waits", e1)

    # E4 (GCP, churn: forced cold starts), run 2
    e4 = json.load(open(os.path.join(DATA, "2026-12-05_gcp-session-vs-per-step", "summary.json")))
    pts = [(f"E4 {'cold' if c else 'warm'}", "e1-waits", 1,
            med(e4, mode="one-call", forced_cold=c), med(e4, mode="per-step", forced_cold=c)) for c in (False, True)]
    report("E4 GCP, churn regime", pts)
    oc_tool = med(e4, mode="one-call", forced_cold=False) - WAITS["e1-waits"][0]
    ps = med(e4, mode="per-step", forced_cold=False)
    w = ps - oc_tool
    print(f"  break-even (one-call slope 1): {w:.2f} s over the span = {w / TURNS_IN_SPAN:.2f} s per model turn")

    # E5 (GCP, stable deployment)
    e5 = json.load(open(os.path.join(DATA, "2026-12-08_gcp-breakeven", "summary.json")))
    pts = [(f"E5 s={s}", "e1-waits", s, med(e5, scale=s, mode="one-call"), med(e5, scale=s, mode="per-step"))
           for s in (0, 0.5, 1, 1.5)]
    out = report("E5 GCP, stable deployment", pts)
    break_even(out)


if __name__ == "__main__":
    main()
