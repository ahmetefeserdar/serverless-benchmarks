"""Checks of the browser-session recorder and replayer that need no browser, model or function.

Run:  python agentic/test_browser_session.py   (or with pytest)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import record_browser as rec  # noqa: E402
import replay_browser_session as rep  # noqa: E402

actions = rec.actions


class FakeLocator:
    def __init__(self, page, how):
        self.page, self.how = page, how

    def nth(self, i):
        return FakeLocator(self.page, self.how + (('nth', i),))

    def click(self):
        self.page.done.append(('click', self.how))

    def fill(self, text):
        self.page.done.append(('fill', self.how, text))

    def press(self, key):
        self.page.done.append(('press', self.how, key))

    def select_option(self, value=None, label=None):
        self.page.done.append(('select', self.how, value, label))

    def aria_snapshot(self):
        return '- button "Send"'


class FakePage:
    url = 'http://127.0.0.1:1/index.html'

    def __init__(self):
        self.done = []

    def goto(self, url, wait_until):
        self.done.append(('goto', url, wait_until))

    def get_by_role(self, role, name, exact):
        return FakeLocator(self, (('role', role, name, exact),))

    def locator(self, selector):
        return FakeLocator(self, (('css', selector),))

    def title(self):
        return 'SeBS contact form'


def test_role_click_uses_exact_name_and_index():
    page = FakePage()
    out = actions.run_action(page, 'http://127.0.0.1:1/',
                             {'op': 'click', 'role': 'link', 'name': 'View', 'index': 2, 'snapshot': True}, 5000)
    assert page.done == [('click', (('role', 'link', 'View', True), ('nth', 2)))]
    assert out.startswith('- Page URL: /index.html\n- Page title: SeBS contact form\n- button "Send"')


def test_css_actions_still_work_for_hand_written_tasks():
    page = FakePage()
    assert actions.run_action(page, 'http://h/', {'op': 'click', 'selector': '#greet'}, 5000) is None
    actions.run_action(page, 'http://h/', {'op': 'select', 'selector': '#sort', 'value': 'price-asc'}, 5000)
    assert page.done == [('click', (('css', '#greet'),)), ('select', (('css', '#sort'),), 'price-asc', None)]


def test_fingerprint():
    # The recorder sees the error text, the function does not: both must give the same expect.
    assert actions.output_fingerprint(False, 'Error: Timeout') == actions.output_fingerprint(False, None) == {'ok': False}
    assert set(actions.output_fingerprint(True, 'page')) == {'ok', 'sha256'}
    assert actions.output_fingerprint(True, None) == {'ok': True}


def test_to_action():
    assert rec.to_action('navigate', {'path': 'index.html'}) == {
        'op': 'navigate', 'path': 'index.html', 'wait_until': 'networkidle', 'snapshot': True}
    assert rec.to_action('select', {'role': 'combobox', 'name': 'Sort by', 'option': 'Price: low to high'}) == {
        'op': 'select', 'role': 'combobox', 'name': 'Sort by', 'label': 'Price: low to high', 'snapshot': True}
    assert rec.to_action('type', {'role': 'textbox', 'name': 'Your name', 'text': 'SeBS', 'submit': True})['submit']
    assert rec.to_action('screenshot', {}) is None


class FakeTab:
    def __init__(self):
        self.actions = []

    def run(self, action):
        self.actions.append(action)
        return True, f"page after {action['op']}", 0.01


def test_record_one_with_mock_model():
    tab = FakeTab()
    steps, messages, answer = rec.record_one(rec.MockLLM(), tab, rec.GOALS['test'], 10, lambda *_: None)
    assert [s['type'] for s in steps] == ['llm', 'tool', 'llm', 'tool', 'llm', 'tool', 'llm']
    assert [a['op'] for a in tab.actions] == ['navigate', 'type', 'click']
    tool = steps[1]
    assert tool['tool'] == 'browser' and tool['session'] == 'tab'
    assert tool['expect'] == actions.output_fingerprint(True, 'page after navigate')
    assert 'Hello, SeBS!' in answer
    assert messages[-1]['role'] == 'assistant'


def test_unknown_tool_is_kept_but_not_run():
    class OneBadCall(rec.MockLLM):
        TURNS = [[('screenshot', {})]]
    tab = FakeTab()
    steps, _, _ = rec.record_one(OneBadCall(), tab, 'x', 5, lambda *_: None)
    assert tab.actions == [] and 'error' in steps[1]


def test_window_starts_at_first_action_and_keeps_final_answer():
    steps = [
        {'type': 'llm', 'latency_s': 2.0},                       # reads the task: not billed
        {'type': 'tool', 'args': {'op': 'bad'}, 'error': 'x'},   # never reached the browser
        {'type': 'llm', 'latency_s': 1.0},                       # before the first real action
        {'type': 'tool', 'args': {'op': 'navigate'}, 'expect': {'ok': True}},
        {'type': 'llm', 'latency_s': 3.0},
        {'type': 'tool', 'args': {'op': 'click'}, 'expect': {'ok': True}},
        {'type': 'llm', 'latency_s': 4.0},                       # final answer: billed
    ]
    before, window = rep.split_window(steps)
    assert before == 3.0
    assert [s['type'] for s in window] == ['tool', 'llm', 'tool', 'llm']
    assert rep.to_function_steps(window)[1] == {'type': 'llm', 'latency_s': 3.0}
    assert rep.to_function_steps(window)[0] == {'type': 'tool', 'args': {'op': 'navigate'}, 'expect': {'ok': True}}


def test_window_without_actions():
    assert rep.split_window([{'type': 'llm', 'latency_s': 1.5}]) == (1.5, [])


def test_breakeven():
    # 5 actions: 4 extra browser starts of 2 s each, spread over 4 model turns -> 2 s per turn.
    assert rep.breakeven_per_turn(5, 4, 2.0) == 2.0
    assert rep.breakeven_per_turn(1, 1, 2.0) == 0.0
    assert rep.breakeven_per_turn(3, 0, 2.0) is None


def test_cost_only_with_platform_prices():
    # 10 s at 1 vCPU and 2 GiB on GCP: 10 x (0.000024 + 2 x 0.0000025) + one call + one read.
    assert abs(rep.cost(10, 2, 'gcp') - (10 * 0.000029 + 0.40 / 1e6 + 0.0004 / 1000)) < 1e-12
    assert rep.cost(10, 2, 'local') is None
    rows = [{'billed_s': 1.0, 'cost_usd': None, 'matches': True}, {'billed_s': 3.0, 'cost_usd': None, 'matches': True}]
    assert 'cost_usd' not in rep.median_row(rows) and rep.median_row(rows)['billed_s'] == 2.0


def test_build_site_matches_input(tmp_path=None):
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        site_dir, archive = rec.build_site('large', tmp)
        assert archive == 'shop.tar.gz'
        catalog = json.load(open(os.path.join(site_dir, 'catalog.json')))
        assert catalog == rec.bench_input.shop_catalog()


if __name__ == '__main__':
    tests = [v for k, v in sorted(globals().items()) if k.startswith('test_')]
    for t in tests:
        t()
        print(f'ok  {t.__name__}')
    print(f'{len(tests)} tests passed')
