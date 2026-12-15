"""Replay recorded browser sessions on a deployed 730.browser function, one invocation per
session, with the browser open the whole time (see experiments/2026-12-10_browser-session.md).

Which model waits are billed (rule agreed for all benchmarks on 2026-12-10): from the first
tool call until the model's final answer. The function has to stay open until then, because
it cannot know which action is the last. The model turns before the first action are waited
on the client and are not billed. Every session is replayed in two modes, alternating which
one goes first in each repetition (D10):

  session         the session's window in ONE invocation, model waits really slept inside it
                  (llm_scale=1): what an agent with the browser open throughout is billed
  session-nowait  the same invocation without the waits (llm_scale=0): the browser work alone;
                  session minus session-nowait should equal the waits (checks the method)

Reported per session (medians over the repetitions), with the field names and definitions of
agentic/compare_invocation_modes.py (the team's shared script for code-exec):
  billed_s    main metric: client round trip of the invocation, so it includes the network
              round trip once per session (~80 ms from a laptop to europe-west1); the platform
              bills only the time inside the function. gb_s = billed_s x memory
  billed_waits_s, billed_waits_n   the model waits slept inside the call, and how many
  phases      download, unpack, driver start, browser launch, context, actions, waits, close
  cold        whether the call started a real new instance (`is_cold`)
  matches     every action gave the same result and page text as while recording
  breakeven   ESTIMATE of the model wait per turn above which keeping the browser open costs
              more than starting a new browser for every action: (actions - 1) x restart cost
              / billed waits. Restart = download + unpack + driver + launch + context + close,
              measured in session-nowait. It ignores restoring the page (cart, form fields),
              which a real split would also pay, so the real break-even is higher. Also per
              session (x billed_waits_n), as in the shared script.
  cost_usd    secondary, only with the platform's own list prices (none locally)

Run:  python agentic/replay_browser_session.py [repeats] --endpoints out_benchmark.json \
          --recordings ../recordings [--results ../results] [--platform local|gcp] [--only S]
The deployment's input (sebs benchmark deploy / sebs local start) selects the site, so deploy
the size the recordings were made for. Results go to <results>/browser-session-<size>.json.
"""
import argparse
import glob
import json
import os
import statistics
import time
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(REPO, 'benchmarks', '700.agentic', '730.browser', 'config.json')
MODES = ['session', 'session-nowait']
RESTART_PHASES = ['download', 'unpack', 'driver_start', 'browser_launch', 'context', 'close']
PHASES = RESTART_PHASES[:5] + ['actions', 'llm_wait', 'close', 'total']

# List prices per platform (USD), the rates of compare_invocation_modes.py's PRICES; the
# memory comes from this benchmark's config.json. One call per session: no storage writes.
PRICES = {
    # Cloud Run (functions gen2 and containers) with request-based billing, Tier 1 regions
    # incl. europe-west1, cloud.google.com/run/pricing, read 2026-12-10. Free tier not subtracted.
    'gcp': {'vcpu_s': 0.000024, 'gib_s': 0.0000025, 'vcpus': 1, 'call': 0.40 / 1e6, 'get': 0.0004 / 1000},
}


def cost(billed_s, memory_gib, platform):
    p = PRICES.get(platform)
    if not p:
        return None
    # One invocation and one storage read (the site archive) per session.
    return billed_s * (p['vcpus'] * p['vcpu_s'] + memory_gib * p['gib_s']) + p['call'] + p['get']


def split_window(steps):
    """-> (model waits before the first action in s, the billed window).

    The window runs from the first action to the end of the trace (the final answer).
    Tool calls that never reached the browser (`error`) are dropped, as in replay.py."""
    steps = [s for s in steps if s['type'] == 'llm' or 'error' not in s]
    first = next((i for i, s in enumerate(steps) if s['type'] == 'tool'), None)
    if first is None:
        return sum(s['latency_s'] for s in steps), []
    return sum(s['latency_s'] for s in steps[:first]), steps[first:]


def to_function_steps(window):
    return [{'type': 'llm', 'latency_s': s['latency_s']} if s['type'] == 'llm'
            else {'type': 'tool', 'args': s['args'], 'expect': s.get('expect')} for s in window]


def breakeven_per_turn(n_actions, n_turns, restart_s):
    """Model wait per turn at which one invocation with the browser open costs the same as
    one invocation per action that starts a new browser each time (estimate, see above)."""
    if n_turns == 0:
        return None
    return max(n_actions - 1, 0) * restart_s / n_turns


def call(endpoint, event):
    """-> (the function's output, client round trip in s, whether a new instance served it)."""
    req = urllib.request.Request(endpoint, data=json.dumps(event).encode(),
                                 headers={'Content-Type': 'application/json'})
    t0 = time.perf_counter()
    r = json.loads(urllib.request.urlopen(req, timeout=900).read())
    return r['result'], time.perf_counter() - t0, bool(r.get('is_cold'))


def replay(endpoint, base, steps, mode, memory_gb, platform):
    event = dict(base, trace=steps, llm_scale=1.0 if mode == 'session' else 0.0)
    event.pop('actions', None)
    out, rtt, cold = call(endpoint, event)
    m, res = out['measurement'], out['result']
    tool_steps = [s for s in res['steps'] if s.get('type') == 'tool']
    row = {'billed_s': rtt, 'gb_s': rtt * memory_gb, 'cost_usd': cost(rtt, memory_gb, platform), 'cold': int(cold),
           'matches': all(s.get('matches_recording', True) for s in tool_steps),
           'failed_actions': sum(not s['ok'] for s in tool_steps),
           'peak_memory_mb': m['peak_memory_kb'] / 1024, 'browser_launched': m['browser_launched']}
    row.update({f'{p}_s': m[f'{p}_time'] / 1e6 for p in PHASES})
    row['restart_s'] = sum(row[f'{p}_s'] for p in RESTART_PHASES)
    return row


def median_row(rows):
    med = {k: statistics.median(r[k] for r in rows) for k in rows[0]
           if not isinstance(rows[0][k], bool) and rows[0][k] is not None}
    med['matches'] = all(r['matches'] for r in rows)
    return med


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('repeats', type=int, nargs='?', default=3)
    ap.add_argument('--endpoints', default=os.environ.get('ENDPOINTS', 'out_benchmark.json'))
    ap.add_argument('--recordings', default=os.environ.get('RECORDINGS', '../recordings'))
    ap.add_argument('--results', default=os.environ.get('RESULTS', '../results'))
    ap.add_argument('--platform', default=os.environ.get('PLATFORM', 'local'))
    ap.add_argument('--only', default=os.environ.get('ONLY'), help='replay only recordings whose name contains this')
    a = ap.parse_args()

    config = json.load(open(CONFIG))
    memory_gb, timeout_s = config['memory'] / 1024, config['timeout']
    cfg = json.load(open(a.endpoints))
    url, base = cfg['functions'][0]['url'], cfg['inputs'][0]
    endpoint = url if url.startswith('http') else f'http://{url}/'

    traces = []
    for path in sorted(glob.glob(os.path.join(a.recordings, 'browser-*.json'))):
        if path.endswith('.transcript.json') or (a.only and a.only not in os.path.basename(path)):
            continue
        trace = json.load(open(path))
        if trace.get('site') == base['site']:
            traces.append(trace)
    if not traces:
        raise SystemExit(f"No recordings for site {base['site']} in {a.recordings}")

    results = {}
    for trace in traces:
        name = trace['trace_id']
        waits_before, window = split_window(trace['steps'])
        steps = to_function_steps(window)
        n_actions = sum(s['type'] == 'tool' for s in window)
        n_turns = sum(s['type'] == 'llm' for s in window)
        waits = sum(s['latency_s'] for s in window if s['type'] == 'llm')
        if not window:
            print(f'\n{name}: no browser action, skipped')
            continue
        # Leaves a minute for the browser work itself.
        if waits > timeout_s - 60:
            print(f'\n{name}: {waits:.0f}s of model waits do not fit the {timeout_s}s timeout, skipped')
            continue

        runs = {m: [] for m in MODES}
        for k in range(a.repeats):
            for mode in (MODES if k % 2 == 0 else MODES[::-1]):
                runs[mode].append(replay(endpoint, base, steps, mode, memory_gb, a.platform))
        med = {m: median_row(rs) for m, rs in runs.items()}
        s, nw = med['session'], med['session-nowait']
        breakeven = breakeven_per_turn(n_actions, n_turns, nw['restart_s'])
        results[name] = {
            'task_done': trace['outcome'].get('task_done'),
            'tool_calls': n_actions, 'llm_turns': sum(x['type'] == 'llm' for x in trace['steps']),
            'billed_waits_s': waits, 'billed_waits_n': n_turns, 'waits_before_s': waits_before,
            'median_wait_s': statistics.median(
                [x['latency_s'] for x in window if x['type'] == 'llm'] or [0]),
            'billed_share_waiting': waits / s['billed_s'],
            'measured_wait_cost_s': s['billed_s'] - nw['billed_s'],
            'breakeven_wait_per_turn_s': breakeven,
            'breakeven_wait_per_session_s': breakeven * n_turns if breakeven is not None else None,
            'modes': med, 'runs': runs,
        }
        r = results[name]
        print(f"\n{name}: {n_actions} actions; billed waits {waits:.1f}s over {n_turns} turns "
              f"(+{waits_before:.1f}s before the first action, not billed)")
        for m in MODES:
            x = med[m]
            c = f"${x['cost_usd']:.7f}" if x.get('cost_usd') is not None else '-'
            print(f"  {m:15} billed {x['billed_s']:7.2f}s  {x['gb_s']:7.2f} GB-s  {c:>11}"
                  f"  launch {x['browser_launch_s']:5.2f}s  actions {x['actions_s']:6.2f}s"
                  f"  waits {x['llm_wait_s']:6.2f}s  cold {x['cold']:.0f}  {'MATCH' if x['matches'] else 'DIVERGED'}")
        be = f"{breakeven:.2f}s/turn = {r['breakeven_wait_per_session_s']:.1f}s/session" if breakeven is not None else '-'
        print(f"  waiting is {r['billed_share_waiting']:.0%} of the session's billed time; measured cost of the waits "
              f"{r['measured_wait_cost_s']:.2f}s for {waits:.2f}s recorded; break-even (estimate) {be}")

    os.makedirs(a.results, exist_ok=True)
    size = traces[0].get('size', 'unknown')
    path = os.path.join(a.results, f'browser-session-{size}.json')
    json.dump({'input': {k: v for k, v in base.items() if k != 'actions'}, 'repeats': a.repeats,
               'platform': a.platform, 'memory_gb': memory_gb, 'timeout_s': timeout_s,
               'function': {k: v for k, v in cfg['functions'][0].items() if k != 'url'},
               'prices': PRICES.get(a.platform), 'definitions': '2026-12-10 (compare_invocation_modes.py)',
               'traces': results}, open(path, 'w'), indent=1)
    print(f'\nwrote {path}')


if __name__ == '__main__':
    main()
