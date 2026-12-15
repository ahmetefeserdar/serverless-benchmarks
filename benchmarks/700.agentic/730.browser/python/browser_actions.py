# Copyright 2020-2025 ETH Zurich and the SeBS authors. All rights reserved.

# Browser actions shared by the function (function.py) and the session recorder
# (agentic/record_browser.py), so a recorded session and its replay do exactly the same work.
# No storage or SeBS imports here: the recorder loads this file outside the function package.

import functools
import hashlib
import http.server
import threading

LAUNCH_ARGS = [
    # The Chromium sandbox needs user namespaces, which function containers do not offer.
    '--no-sandbox',
    # /dev/shm is tiny in containers; Chromium uses /tmp instead.
    '--disable-dev-shm-usage',
    '--disable-gpu',
    # Only localhost resolves: snapshots cannot load anything from the live web.
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
]
ACTION_TIMEOUT_MS = 15000
VIEWPORT = {'width': 1280, 'height': 800}


class SiteServer:
    """Serves an unpacked website snapshot on a free localhost port, counting requests."""

    def __init__(self, directory):
        self.requests = 0
        self.bytes_sent = 0
        server = self

        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def send_head(self):
                server.requests += 1
                return super().send_head()

            def copyfile(self, source, outputfile):
                data = source.read()
                server.bytes_sent += len(data)
                outputfile.write(data)

        self.httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=directory))
        self.url = f'http://127.0.0.1:{self.httpd.server_address[1]}/'
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def truncate(text, max_length):
    if len(text) <= max_length:
        return text
    return text[:max_length] + f'\n\n<error>Content truncated: {len(text)} characters in total.</error>'


def locate(page, action):
    """The element an action works on: a CSS `selector` (hand-written tasks) or, for recorded
    agents, the `role` and accessible `name` the model read in the snapshot, e.g. button "Send".
    `index` picks one of several equal matches, such as the "View" links of a product list."""
    if 'selector' in action:
        return page.locator(action['selector'])
    locator = page.get_by_role(action['role'], name=action['name'], exact=True)
    return locator.nth(action['index']) if 'index' in action else locator


def page_snapshot(page, base_url, max_length):
    """What Playwright MCP returns to the model after an action: where the page is, and its
    accessibility tree as text."""
    path = page.url.replace(base_url, '/')
    tree = page.locator('body').aria_snapshot()
    return truncate(f'- Page URL: {path}\n- Page title: {page.title()}\n{tree}', max_length)


def run_action(page, base_url, action, max_length):
    """Performs one agent action; returns the text the agent reads after it, if any.

    With `"snapshot": true` an action also returns a snapshot of the page afterwards, as
    Playwright MCP does for every action; recorded agents use this."""
    op = action['op']
    if op == 'navigate':
        page.goto(base_url + action.get('path', ''), wait_until=action.get('wait_until', 'load'))
    elif op == 'click':
        locate(page, action).click()
    elif op == 'type':
        target = locate(page, action)
        target.fill(action['text'])
        if action.get('submit'):
            target.press('Enter')
    elif op == 'select':
        if 'label' in action:
            locate(page, action).select_option(label=action['label'])
        else:
            locate(page, action).select_option(action['value'])
    elif op == 'press':
        page.keyboard.press(action['key'])
    elif op == 'wait_for':
        page.get_by_text(action['text']).first.wait_for()
    elif op == 'snapshot':
        if action.get('snapshot'):
            return page_snapshot(page, base_url, max_length)
        # What Playwright MCP returns to the model: the page's accessibility tree as text.
        return truncate(page.locator('body').aria_snapshot(), max_length)
    elif op == 'extract_text':
        return truncate(page.inner_text(action.get('selector', 'body')), max_length)
    elif op == 'screenshot':
        image = page.screenshot(full_page=action.get('full_page', False))
        return {'screenshot_bytes': len(image), 'screenshot_sha256': hashlib.sha256(image).hexdigest()}
    else:
        raise ValueError(f'Unknown action: {op}')
    if action.get('snapshot'):
        return page_snapshot(page, base_url, max_length)
    return None


def output_fingerprint(ok, output):
    """What a replay must reproduce for one action: whether it succeeded, and a hash of the
    text the agent read (the sites are pinned, so the same action gives the same page). A
    failed action only has to fail again: its error message is not compared."""
    expect = {'ok': ok}
    if ok and isinstance(output, str):
        expect['sha256'] = hashlib.sha256(output.encode()).hexdigest()
    return expect
