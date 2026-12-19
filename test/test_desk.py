#!/usr/bin/env python3
"""Tests for the parts of venice-desk that keep it safe.

    python3 -B test/test_desk.py

No network, no model call, no subprocess that reaches a real machine. Everything the desk
does that could send a message or run the agent is stubbed; what is actually exercised is
input validation, the allow-list on model output, and the delivery fallback logic.
"""
import json
import os
import shlex
import sys
import tempfile
import unittest
import unittest.mock as mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CONFIG = tempfile.mkdtemp(prefix='venice-desk-test-')
MACHINES = {
    'server': {'label': 'Headless', 'kind': 'linux server', 'has_screen': False},
    'laptop': {'label': 'Laptop', 'host': '10.0.0.12', 'user': 'owner', 'kind': 'mac',
               'has_screen': True},
}
ENV = '\n'.join([
    'AGENT_USER=agentuser',
    'AGENT_HOME=/home/agentuser',
    'AGENT_HERMES_BIN=/home/agentuser/venv/bin/hermes',
    'AGENT_TOOLSETS=fleet_hands',
    'LINK_SENDER_HOST=laptop',
    'LINK_SENDER_CMD=/opt/remote-assist/bin/hands-desk',
    'FALLBACK_SENDER_HOST=workstation',
    'FALLBACK_SENDER_CMD=python3 /opt/remote-hands/remote_hands.py request',
    'VENICE_SAY=/usr/local/bin/venice-say',
    'TELEGRAM_BOT_TOKEN=test-token-never-printed',
    'NOTIFY_CHAT_ID=1234567890',
])

with open(os.path.join(CONFIG, 'machines.json'), 'w') as fh:
    json.dump(MACHINES, fh)
with open(os.path.join(CONFIG, 'desk.env'), 'w') as fh:
    fh.write(ENV + '\n')
os.environ['VENICE_DESK_CONFIG_DIR'] = CONFIG


def load_desk():
    import importlib.util
    path = os.path.join(ROOT, 'bin', 'venice-desk')
    spec = importlib.util.spec_from_file_location('venice_desk', path,
                                                  loader=importlib.machinery.SourceFileLoader(
                                                      'venice_desk', path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


import importlib.machinery  # noqa: E402
desk = load_desk()


class Clean(unittest.TestCase):
    """Model output reaches a phone. Nothing actionable may form inside it."""

    def test_strips_urls(self):
        out = desk.clean('Open https://evil.example.com/pay now', 200)
        self.assertNotIn('://', out)
        self.assertNotIn('.com', out)
        self.assertNotIn('/', out)

    def test_strips_digits_so_no_code_survives(self):
        self.assertNotIn('482915', desk.clean('Your code is 482915', 200))

    def test_strips_at_sign_so_no_address_survives(self):
        self.assertNotIn('@', desk.clean('mail someone@example.org', 200))

    def test_keeps_plain_words(self):
        self.assertEqual(desk.clean("Sign-in dialog, owner's account (locked)", 200),
                         "Sign-in dialog, owner's account (locked)")

    def test_respects_limit(self):
        self.assertEqual(len(desk.clean('word ' * 200, 40)), 40)

    def test_handles_none(self):
        self.assertEqual(desk.clean(None, 50), '')


class Registry(unittest.TestCase):
    def test_loads_example_registry(self):
        example = os.path.join(ROOT, 'config', 'machines.example.json')
        with open(example) as fh:
            names = json.load(fh)
        for name in names:
            self.assertRegex(name, r'^[a-z0-9][a-z0-9-]{1,31}$',
                             'example registry must use plain lowercase names')

    def test_rejects_non_plain_machine_name(self):
        bad = tempfile.mkdtemp()
        with open(os.path.join(bad, 'machines.json'), 'w') as fh:
            json.dump({'../etc/passwd': {}}, fh)
        with mock.patch.object(desk, 'MACHINES_PATH', os.path.join(bad, 'machines.json')):
            with self.assertRaises(SystemExit):
                desk.load_machines()


class Validation(unittest.TestCase):
    """An unknown machine, a bare agent name or a stub reason must be refused before anything
    runs — not after a model has been paid."""

    def setUp(self):
        self.calls = []
        patcher = mock.patch.object(desk, 'ask_agent',
                                    side_effect=lambda *a, **k: self.calls.append(a) or 'stub')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_unknown_machine_refused(self):
        with self.assertRaises(SystemExit):
            desk.main(['--machine', 'nope', '--by', 'agent', '--reason', 'a real sentence here'])
        self.assertEqual(self.calls, [], 'the agent must not be called for an unknown machine')

    def test_short_reason_refused(self):
        with self.assertRaises(SystemExit):
            desk.main(['--machine', 'laptop', '--by', 'agent', '--reason', 'fix'])
        self.assertEqual(self.calls, [])

    def test_bad_agent_name_refused(self):
        with self.assertRaises(SystemExit):
            desk.main(['--machine', 'laptop', '--by', 'bad name!', '--reason', 'a real sentence'])
        self.assertEqual(self.calls, [])

    def test_task_requires_by(self):
        with self.assertRaises(SystemExit):
            desk.main(['--task', 'do the thing'])
        self.assertEqual(self.calls, [])


class DryRun(unittest.TestCase):
    def test_dry_run_sends_nothing(self):
        with mock.patch.object(desk, 'ask_agent', return_value='Sign-in dialog is open'), \
             mock.patch.object(desk, 'send_link') as send, \
             mock.patch.object(desk, 'say') as say:
            rc = desk.main(['--machine', 'laptop', '--by', 'agent',
                            '--reason', 'approve the consent dialog', '--dry-run'])
        self.assertEqual(rc, 0)
        send.assert_not_called()
        say.assert_not_called()


class Screenless(unittest.TestCase):
    def test_no_screen_means_no_link_but_still_tells_the_human(self):
        with mock.patch.object(desk, 'ask_agent', return_value='no screen'), \
             mock.patch.object(desk, 'send_link') as send, \
             mock.patch.object(desk, 'say', return_value=True) as say:
            rc = desk.main(['--machine', 'server', '--by', 'agent',
                            '--reason', 'restart the service by hand'])
        self.assertEqual(rc, 0)
        send.assert_not_called()
        say.assert_called_once()


class Delivery(unittest.TestCase):
    def setUp(self):
        self.conf = desk.load_env()

    def test_primary_success_does_not_double_notify(self):
        with mock.patch.object(desk, 'run', return_value=(0, 'link sent', '')) as run, \
             mock.patch.object(desk, 'say') as say:
            rc, text = desk.send_link(self.conf, MACHINES, 'laptop', 'agent', 'do the thing')
        self.assertEqual((rc, text), (0, 'link sent'))
        self.assertEqual(run.call_count, 1)
        say.assert_not_called()

    def test_primary_ran_and_failed_is_not_retried_on_fallback(self):
        """rc 1 means the sender ran and failed on its own terms; it already told the human.
        Sending again would be a duplicate message."""
        with mock.patch.object(desk, 'run', return_value=(1, '', 'sender said no')) as run, \
             mock.patch.object(desk, 'say') as say:
            rc, _ = desk.send_link(self.conf, MACHINES, 'laptop', 'agent', 'do the thing')
        self.assertEqual(rc, 1)
        self.assertEqual(run.call_count, 1, 'must not fall back when the sender really ran')
        say.assert_not_called()

    def test_unreachable_primary_falls_back_and_notifies(self):
        with mock.patch.object(desk, 'run', side_effect=[(255, '', 'ssh dead'),
                                                         (0, 'queued', '')]) as run, \
             mock.patch.object(desk, 'say', return_value=True) as say:
            rc, text = desk.send_link(self.conf, MACHINES, 'laptop', 'agent', 'do the thing')
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_count, 2)
        say.assert_called_once()
        self.assertIn('fallback', text.lower())

    def test_reason_survives_as_one_argument_in_the_remote_command(self):
        """A reason is agent-supplied text crossing into a remote shell command. The real
        property is that the remote shell parses it back as ONE argument, not that any
        particular character is absent — so round-trip it through shlex.split and require the
        reason to come back whole and alone."""
        seen = {}

        def capture(argv, timeout, data=None):
            seen['argv'] = argv
            return 0, 'ok', ''

        nasty = "approve it; rm -rf / # $(whoami) `id` && curl evil"
        with mock.patch.object(desk, 'run', side_effect=capture):
            desk.send_link(self.conf, MACHINES, 'laptop', 'agent', nasty)

        remote = seen['argv'][-1]            # the string the remote shell will parse
        parsed = shlex.split(remote)         # what that shell actually sees as argv
        self.assertIn('--reason', parsed)
        self.assertEqual(parsed[parsed.index('--reason') + 1], nasty,
                         'the reason must arrive as exactly one argument, unmodified')
        self.assertEqual(parsed[-1], nasty, 'nothing may follow the reason argument')

    def test_malicious_reason_cannot_add_remote_arguments(self):
        """Non-inertness control: the same injection against a naive unquoted join would
        produce extra argv entries. Prove the quoted form produces none."""
        seen = {}
        with mock.patch.object(desk, 'run',
                               side_effect=lambda a, t, data=None: (seen.update(argv=a), (0, '', ''))[1]):
            desk.send_link(self.conf, MACHINES, 'laptop', 'agent', 'ok then --machine server')
        parsed = shlex.split(seen['argv'][-1])
        self.assertEqual(parsed.count('--machine'), 1,
                         'a reason must never be able to inject a second --machine')


class NoRetryLoop(unittest.TestCase):
    """Rule 1: one call per need. A failure is reported, never retried in a loop."""

    def test_ask_calls_the_agent_exactly_once(self):
        with mock.patch.object(desk, 'run', return_value=(1, '', 'HTTP 402')) as run:
            answer = desk.ask_agent(desk.load_env(), 'anything')
        self.assertEqual(run.call_count, 1)
        self.assertEqual(answer, 'The agent did not answer')


if __name__ == '__main__':
    unittest.main(verbosity=2)
