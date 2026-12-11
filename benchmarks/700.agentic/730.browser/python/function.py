# Copyright 2020-2025 ETH Zurich and the SeBS authors. All rights reserved.

# Browser tool of an AI agent, following the Playwright MCP server (microsoft/playwright-mcp)
# and browser-use: a headless Chromium opens a page, performs a sequence of actions (click,
# type, select, wait), and returns what the agent reads next (an accessibility snapshot or the
# page text) and optionally a screenshot.
#
# Pages are stored website snapshots, downloaded from object storage and served on localhost;
# all other hosts are unreachable, so a replay never depends on the live web.
#
# Two inputs:
# - "actions": a fixed list of actions (the hand-written tasks of input.py); stops at the
#   first failing action.
# - "trace": one recorded agent session (agentic/record_browser.py), replayed in ONE
#   invocation with the browser open throughout. "llm" steps sleep latency_s * llm_scale
#   while the tab stays open, as the function would wait for the model; "tool" steps run
#   their action. A failed action is reported and the session goes on, because the recorded
#   agent got the error back and continued.

import glob
import io
import os
import shutil
import tarfile
import tempfile
import time

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from . import storage
from .browser_actions import (ACTION_TIMEOUT_MS, LAUNCH_ARGS, VIEWPORT, SiteServer,
                              output_fingerprint, run_action)
client = storage.storage.get_instance()

BROWSER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'browser')
CHROME = (glob.glob(os.path.join(BROWSER_DIR, 'chromium_headless_shell-*', '*', 'chrome-headless-shell')) or [None])[0]

# Chromium and Playwright's Node.js driver load the bundled libraries (see package.sh).
os.environ['LD_LIBRARY_PATH'] = os.path.join(BROWSER_DIR, 'lib') + ':' + os.environ.get('LD_LIBRARY_PATH', '')

# Kept between warm invocations when the caller asks to reuse the browser.
_playwright = None
_browser = None


def fontconfig_file():
    # The font directory is only known at runtime (the package location differs per platform).
    path = os.path.join(tempfile.gettempdir(), 'sebs-browser-fonts.conf')
    if not os.path.exists(path):
        with open(path, 'w') as f:
            f.write(f"""<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <dir>{os.path.join(BROWSER_DIR, 'fonts')}</dir>
  <cachedir>{os.path.join(tempfile.gettempdir(), 'fontconfig')}</cachedir>
  <alias><family>sans-serif</family><prefer><family>Liberation Sans</family></prefer></alias>
  <alias><family>serif</family><prefer><family>Liberation Serif</family></prefer></alias>
  <alias><family>monospace</family><prefer><family>Liberation Mono</family></prefer></alias>
</fontconfig>
""")
    return path


def process_tree_memory_kb():
    """Memory of this process and all descendants (Node.js driver, Chromium processes).

    Uses PSS (proportional set size), which splits shared pages between processes, so the
    sum is not inflated by the libraries every Chromium process maps. Linux only.
    """
    parents = {}
    for entry in os.listdir('/proc'):
        if entry.isdigit():
            try:
                with open(f'/proc/{entry}/stat') as f:
                    # The command name may contain spaces; fields after ')' are fixed.
                    parents[int(entry)] = int(f.read().rsplit(')', 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                pass
    tree, frontier = {os.getpid()}, [os.getpid()]
    while frontier:
        pid = frontier.pop()
        for child, parent in parents.items():
            if parent == pid and child not in tree:
                tree.add(child)
                frontier.append(child)
    total = 0
    for pid in tree:
        try:
            with open(f'/proc/{pid}/smaps_rollup') as f:
                total += next(int(line.split()[1]) for line in f if line.startswith('Pss:'))
        except (OSError, StopIteration):
            pass
    return total, len(tree)


def get_browser(reuse):
    global _playwright, _browser
    if reuse and _browser is not None and _browser.is_connected():
        return _browser, False, 0.0, 0.0

    close_browser()
    begin = time.perf_counter()
    # Playwright for Python drives the browser through a Node.js process.
    _playwright = sync_playwright().start()
    driver_start = time.perf_counter() - begin

    begin = time.perf_counter()
    env = dict(os.environ, HOME=tempfile.gettempdir())
    # Code packages bundle Chromium and its fonts (package.sh); container images install both
    # system-wide (Dockerfile.gcp), and Playwright then finds its own browser.
    if os.path.isdir(os.path.join(BROWSER_DIR, 'fonts')):
        env['FONTCONFIG_FILE'] = fontconfig_file()
    _browser = _playwright.chromium.launch(executable_path=CHROME, args=LAUNCH_ARGS, env=env)
    launch = time.perf_counter() - begin
    return _browser, True, driver_start, launch


def close_browser():
    global _playwright, _browser
    if _browser is not None:
        try:
            _browser.close()
        except PlaywrightError:
            pass
    if _playwright is not None:
        _playwright.stop()
    _playwright, _browser = None, None


def session_plan(event):
    """-> (steps to run, whether to stop at the first failed action, llm wait scale).

    Steps are ("llm", latency_s) or ("tool", action, expect)."""
    if 'trace' in event:
        plan = [('llm', s['latency_s']) if s['type'] == 'llm' else ('tool', s['args'], s.get('expect'))
                for s in event['trace']]
        return plan, False, float(event.get('llm_scale', 1.0))
    return [('tool', a, None) for a in event['actions']], True, 0.0


def handler(event):
    bucket = event['bucket']['bucket']
    site_key = os.path.join(event['bucket']['input'], event['site'])
    plan, stop_on_error, llm_scale = session_plan(event)
    max_length = event.get('max_length', 5000)
    reuse = event.get('reuse_browser', False)

    total_begin = time.perf_counter()

    begin = time.perf_counter()
    archive = client.download_stream(bucket, site_key)
    download_time = time.perf_counter() - begin

    begin = time.perf_counter()
    site_dir = tempfile.mkdtemp()
    with tarfile.open(fileobj=io.BytesIO(archive), mode='r:gz') as tar:
        tar.extractall(site_dir)
    server = SiteServer(site_dir)
    unpack_time = time.perf_counter() - begin

    browser, launched, driver_start_time, launch_time = get_browser(reuse)

    begin = time.perf_counter()
    context = browser.new_context(viewport=VIEWPORT)
    context.set_default_timeout(ACTION_TIMEOUT_MS)
    page = context.new_page()
    # Includes requests to other hosts, which cannot resolve.
    failed = []
    page.on('requestfailed', lambda request: failed.append(request.url))
    context_time = time.perf_counter() - begin

    steps, content, screenshots = [], '', []
    peak_memory_kb, peak_processes = 0, 0
    actions_time, llm_wait_time = 0.0, 0.0
    try:
        for entry in plan:
            begin = time.perf_counter()
            if entry[0] == 'llm':
                # The model is thinking; the tab stays open and the function stays billed.
                time.sleep(entry[1] * llm_scale)
                waited = time.perf_counter() - begin
                llm_wait_time += waited
                steps.append({'type': 'llm', 'time': waited * 1e6})
                continue

            _, action, expect = entry
            step = {'type': 'tool', 'op': action['op']}
            output = None
            try:
                output = run_action(page, server.url, action, max_length)
                step['ok'] = True
                if isinstance(output, str):
                    content = output
                    step['chars'] = len(output)
                elif isinstance(output, dict):
                    screenshots.append(output)
                    step.update(output)
            except (PlaywrightError, KeyError, ValueError) as e:
                # An agent would see the error and decide what to do.
                step['ok'] = False
                step['error'] = str(e).splitlines()[0]
            elapsed = time.perf_counter() - begin
            actions_time += elapsed
            step['time'] = elapsed * 1e6
            if expect is not None:
                step['matches_recording'] = output_fingerprint(step['ok'], output) == expect
            memory_kb, processes = process_tree_memory_kb()
            peak_memory_kb = max(peak_memory_kb, memory_kb)
            peak_processes = max(peak_processes, processes)
            steps.append(step)
            if stop_on_error and not step['ok']:
                break
        title, final_path = page.title(), page.url.replace(server.url, '/')
    finally:
        begin = time.perf_counter()
        context.close()
        if not reuse:
            close_browser()
        server.close()
        shutil.rmtree(site_dir, ignore_errors=True)
        close_time = time.perf_counter() - begin

    total_time = time.perf_counter() - total_begin
    browser_time = driver_start_time + launch_time + context_time + actions_time + close_time
    return {
        'result': {
            'title': title,
            'url': final_path,
            'content': content,
            'steps': steps,
            'screenshots': screenshots,
        },
        'measurement': {
            # Microseconds, as in the other benchmarks. fetch_time and compute_time follow
            # 710.web-fetch: getting the input versus working on it.
            'fetch_time': (download_time + unpack_time) * 1e6,
            'compute_time': browser_time * 1e6,
            'download_time': download_time * 1e6,
            'unpack_time': unpack_time * 1e6,
            'driver_start_time': driver_start_time * 1e6,
            'browser_launch_time': launch_time * 1e6,
            'context_time': context_time * 1e6,
            'actions_time': actions_time * 1e6,
            'llm_wait_time': llm_wait_time * 1e6,
            'close_time': close_time * 1e6,
            'total_time': total_time * 1e6,
            'browser_launched': launched,
            'peak_memory_kb': peak_memory_kb,
            'peak_processes': peak_processes,
            'site_bytes': len(archive),
            'requests_served': server.requests,
            'bytes_served': server.bytes_sent,
            'requests_failed': len(failed),
            'chromium_version': browser.version,
        }
    }
