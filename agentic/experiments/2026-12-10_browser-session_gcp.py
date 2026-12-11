"""Runs Part 2 of 2026-12-10_browser-session.md on GCP: deploys 730.browser as a Cloud Run
container (D15), replays the recorded sessions, and always deletes the function at the end,
also when the replay fails (D12).

    SEBS_CMD="$HOME/.config/dphpc/muse-run sebs" python agentic/experiments/2026-12-10_browser-session_gcp.py large 3

SEBS_CMD defaults to `sebs`, with credentials from GOOGLE_APPLICATION_CREDENTIALS. Everything it
writes, including the function address, goes to experiments/private/ (git-ignored): run
agentic/redact.py on the result before copying it out.
"""
import argparse
import json
import os
import shlex
import subprocess
import sys

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PRIVATE = os.path.join(REPO, 'agentic', 'experiments', 'private', '2026-12-10_browser-session')
CONFIG = os.path.join(REPO, 'agentic', 'configs', 'gcp.json')
BENCHMARK_CONFIG = os.path.join(REPO, 'benchmarks', '700.agentic', '730.browser', 'config.json')


def sebs(*args):
    cmd = shlex.split(os.environ.get('SEBS_CMD', 'sebs')) + list(args)
    print('+', ' '.join(cmd), flush=True)
    subprocess.run(cmd, cwd=REPO, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('size', choices=['test', 'small', 'large'])
    ap.add_argument('repeats', type=int, nargs='?', default=3)
    ap.add_argument('--recordings', default=os.path.join(REPO, '..', 'recordings'))
    ap.add_argument('--only', default=None)
    a = ap.parse_args()

    os.makedirs(PRIVATE, exist_ok=True)
    endpoints = os.path.join(PRIVATE, f'out_730.gcp.{a.size}.json')
    memory = json.load(open(BENCHMARK_CONFIG))['memory']
    try:
        sebs('benchmark', 'deploy', '730.browser', a.size, endpoints,
             '--config', CONFIG, '--deployment', 'gcp', '--system-variant', 'container',
             '--memory', str(memory), '--update-storage', '--output-dir', PRIVATE)
        env = dict(os.environ, ENDPOINTS=endpoints, RESULTS=PRIVATE, PLATFORM='gcp',
                   RECORDINGS=a.recordings)
        if a.only:
            env['ONLY'] = a.only
        subprocess.run([sys.executable, os.path.join(REPO, 'agentic', 'replay_browser_session.py'),
                        str(a.repeats)], cwd=REPO, env=env, check=True)
    finally:
        sebs('resources', 'cleanup', '--resource-type', 'functions',
             '--config', CONFIG, '--deployment', 'gcp', '--output-dir', PRIVATE)


if __name__ == '__main__':
    main()
