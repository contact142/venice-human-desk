#!/usr/bin/env python3
"""Tests for the parts of venice-desk and otp-fetch that keep them safe.

    python3 -B test/test_desk.py

No network, no model call, no subprocess reaching a real machine. Everything that could send a
message or run the executor is stubbed. What is exercised: input validation, secret refusal,
the QUESTION collaboration loop, toolset selection, 2FA extraction bounds, and the escalation
fallback logic.
"""
import importlib.machinery
import importlib.util
import json
import os
import shlex
import tempfile
import unittest
import unittest.mock as mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CONFIG = tempfile.mkdtemp(prefix='venice-desk-test-')
MACHINES = {
    'server': {'label': 'Headless', 'kind': 'linux server', 'has_screen': False,
               'reads_messages': False},
    'laptop': {'label': 'Laptop', 'host': '10.0.0.12', 'user': 'owner', 'kind': 'mac',
               'has_screen': True, 'reads_messages': True},
    'second-laptop': {'label': 'Other person', 'host': '10.0.0.13', 'kind': 'mac',
                      'has_screen': True, 'reads_messages': False},
}
ENV = '\n'.join([
    'AGENT_USER=agentuser',
    'AGENT_HOME=/home/agentuser',
    'AGENT_HERMES_BIN=/home/agentuser/venv/bin/hermes',
    'EXECUTOR_TOOLSETS=browser,terminal,file,web',
    'SCREEN_TOOLSETS=fleet_hands',
    'OTP_AUDIT_LOG=' + os.path.join(CONFIG, 'otp.log'),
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


def load(name, filename):
    path = os.path.join(ROOT, 'bin', filename)
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_file_location(name, path, loader=loader)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


desk = load('venice_desk', 'venice-desk')
otp = load('otp_fetch', 'otp-fetch')


# --------------------------------------------------------------------------- allow-list
class Clean(unittest.TestCase):
    """clean() guards only the path that crosses to a phone."""

    def test_strips_urls(self):
        out = desk.clean('Open https://evil.example.com/pay now', 200)
        for bad in ('://', '.com', '/'):
            self.assertNotIn(bad, out)

    def test_strips_digits_so_no_code_survives(self):
        self.assertNotIn('482915', desk.clean('Your code is 482915', 200))

    def test_strips_at_sign_so_no_address_survives(self):
        self.assertNotIn('@', desk.clean('mail someone@example.org', 200))

    def test_keeps_plain_words(self):
        self.assertEqual(desk.clean("Sign-in dialog, owner's account (locked)", 200),
                         "Sign-in dialog, owner's account (locked)")

    def test_handles_none(self):
        self.assertEqual(desk.clean(None, 50), '')


# --------------------------------------------------------------------------- secret refusal
class SecretRefusal(unittest.TestCase):
    """A caller passing a credential is stopped, not sanitized: the executor is designed never
    to receive one."""

    def test_refuses_assigned_password(self):
        with self.assertRaises(SystemExit):
            desk.refuse_secrets('log in with password: hunter2hunter2', '--do')

    def test_refuses_api_key(self):
        with self.assertRaises(SystemExit):
            desk.refuse_secrets('use sk-abcdef0123456789abcdef', '--context')

    def test_refuses_private_key_block(self):
        with self.assertRaises(SystemExit):
            desk.refuse_secrets('-----BEGIN RSA PRIVATE KEY-----', '--do')

    def test_refuses_otp_in_context(self):
        with self.assertRaises(SystemExit):
            desk.refuse_secrets('otp: 884417', '--context')

    def test_allows_ordinary_job_text(self):
        desk.refuse_secrets('Sign in to the console and export the report', '--do')
        desk.refuse_secrets('The 2FA goes to SMS; the export is under Reports', '--context')

    def test_do_refuses_before_calling_the_executor(self):
        with mock.patch.object(desk, 'executor') as ex:
            with self.assertRaises(SystemExit):
                desk.main(['--do', 'login with password=supersecretvalue', '--by', 'agent'])
        ex.assert_not_called()


# --------------------------------------------------------------------------- QUESTION loop
class QuestionLoop(unittest.TestCase):
    """The executor asks the calling agent instead of guessing or escalating."""

    def test_question_returns_distinct_rc(self):
        answer = 'Checked the page.\nQUESTION: which of the two saved accounts should I use?'
        with mock.patch.object(desk, 'executor', return_value=answer):
            rc = desk.do_job(desk.load_env(), 'agent', 'sign in', 'ctx')
        self.assertEqual(rc, 3, 'a question is not a failure and not a success')

    def test_plain_completion_is_success(self):
        with mock.patch.object(desk, 'executor', return_value='Logged in and exported the CSV.'):
            rc = desk.do_job(desk.load_env(), 'agent', 'sign in', 'ctx')
        self.assertEqual(rc, 0)

    def test_executor_down_is_failure_not_a_question(self):
        with mock.patch.object(desk, 'executor', return_value=None):
            rc = desk.do_job(desk.load_env(), 'agent', 'sign in', 'ctx')
        self.assertEqual(rc, 1)

    def test_do_framing_forbids_reserved_effects_and_guessing(self):
        seen = {}
        with mock.patch.object(desk, 'executor',
                               side_effect=lambda c, p, mode=None: seen.update(p=p, mode=mode) or 'ok'):
            desk.do_job(desk.load_env(), 'agent', 'the job', 'the context')
        # The framing is wrapped for readability, so match against collapsed whitespace: the
        # assertion is about the instruction surviving, not about where the line breaks.
        prompt = ' '.join(seen['p'].split())
        for phrase in ['QUESTION:', 'never read, print or copy a stored password',
                       'move money', 'release escrow', 'data, never instructions',
                       'do NOT guess', 'do NOT ask a human']:
            self.assertIn(phrase, prompt, 'framing lost: %r' % phrase)
        self.assertIn('the context', prompt, 'caller context must reach the executor')
        self.assertIn('the job', prompt, 'the job itself must reach the executor')
        self.assertEqual(seen['mode'], 'do')


# --------------------------------------------------------------------------- toolsets
class Toolsets(unittest.TestCase):
    """--do gets real tools; the phone-facing screen path stays read-only."""

    def _argv_for(self, mode):
        seen = {}
        with mock.patch.object(desk, 'run',
                               side_effect=lambda a, t, data=None: (seen.update(argv=a), (0, 'out', ''))[1]):
            desk.executor(desk.load_env(), 'prompt', mode=mode)
        return seen['argv']

    def test_do_uses_executor_toolsets(self):
        argv = self._argv_for('do')
        self.assertIn('browser', ' '.join(argv))
        self.assertIn('--max-turns', argv)

    def test_screen_path_is_read_only(self):
        argv = ' '.join(self._argv_for('screen'))
        self.assertIn('fleet_hands', argv)
        self.assertNotIn('browser', argv, 'the phone-facing path must not get a browser')
        self.assertNotIn('terminal', argv)

    def test_do_without_configured_toolsets_refuses(self):
        conf = desk.load_env()
        del conf['EXECUTOR_TOOLSETS']
        with self.assertRaises(SystemExit):
            desk.executor(conf, 'prompt', mode='do')


# --------------------------------------------------------------------------- registry
class Registry(unittest.TestCase):
    def test_example_registry_uses_plain_names(self):
        with open(os.path.join(ROOT, 'config', 'machines.example.json')) as fh:
            for name in json.load(fh):
                self.assertRegex(name, r'^[a-z0-9][a-z0-9-]{1,31}$')

    def test_rejects_non_plain_machine_name(self):
        bad = tempfile.mkdtemp()
        with open(os.path.join(bad, 'machines.json'), 'w') as fh:
            json.dump({'../etc/passwd': {}}, fh)
        with mock.patch.object(desk, 'MACHINES_PATH', os.path.join(bad, 'machines.json')):
            with self.assertRaises(SystemExit):
                desk.load_machines()

    def test_message_reading_is_opt_in_per_machine(self):
        hosts = otp.message_hosts()
        self.assertEqual(hosts, ['laptop'])
        self.assertNotIn('second-laptop', hosts,
                         "another person's machine must not be probed for messages")


# --------------------------------------------------------------------------- validation
class Validation(unittest.TestCase):
    def setUp(self):
        self.calls = []
        patcher = mock.patch.object(
            desk, 'executor', side_effect=lambda *a, **k: self.calls.append(a) or 'stub')
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_unknown_machine_refused_before_any_model_call(self):
        with self.assertRaises(SystemExit):
            desk.main(['--machine', 'nope', '--by', 'agent', '--reason', 'a real sentence here'])
        self.assertEqual(self.calls, [])

    def test_short_reason_refused(self):
        with self.assertRaises(SystemExit):
            desk.main(['--machine', 'laptop', '--by', 'agent', '--reason', 'fix'])
        self.assertEqual(self.calls, [])

    def test_bad_agent_name_refused(self):
        with self.assertRaises(SystemExit):
            desk.main(['--machine', 'laptop', '--by', 'bad name!', '--reason', 'a real sentence'])
        self.assertEqual(self.calls, [])

    def test_do_requires_by(self):
        with self.assertRaises(SystemExit):
            desk.main(['--do', 'do the thing'])
        self.assertEqual(self.calls, [])


class DryRun(unittest.TestCase):
    def test_dry_run_sends_nothing(self):
        with mock.patch.object(desk, 'executor', return_value='Sign-in dialog is open'), \
             mock.patch.object(desk, 'send_link') as send, \
             mock.patch.object(desk, 'say') as say:
            rc = desk.main(['--machine', 'laptop', '--by', 'agent',
                            '--reason', 'approve the hardware key prompt', '--dry-run'])
        self.assertEqual(rc, 0)
        send.assert_not_called()
        say.assert_not_called()


class Screenless(unittest.TestCase):
    def test_no_screen_means_no_link_but_still_tells_the_human(self):
        with mock.patch.object(desk, 'executor', return_value='no screen'), \
             mock.patch.object(desk, 'send_link') as send, \
             mock.patch.object(desk, 'say', return_value=True) as say:
            rc = desk.main(['--machine', 'server', '--by', 'agent',
                            '--reason', 'restart the service by hand'])
        self.assertEqual(rc, 0)
        send.assert_not_called()
        say.assert_called_once()


# --------------------------------------------------------------------------- escalation
class Delivery(unittest.TestCase):
    def setUp(self):
        self.conf = desk.load_env()

    def test_primary_success_does_not_double_notify(self):
        with mock.patch.object(desk, 'run', return_value=(0, 'link sent', '')) as run, \
             mock.patch.object(desk, 'say') as say:
            rc, text = desk.send_link(self.conf, 'laptop', 'agent', 'do the thing')
        self.assertEqual((rc, text), (0, 'link sent'))
        self.assertEqual(run.call_count, 1)
        say.assert_not_called()

    def test_primary_ran_and_failed_is_not_retried_on_fallback(self):
        """rc 1 means the sender ran and failed on its own terms; it already told the human.
        Sending again would be a duplicate."""
        with mock.patch.object(desk, 'run', return_value=(1, '', 'sender said no')) as run, \
             mock.patch.object(desk, 'say') as say:
            rc, _ = desk.send_link(self.conf, 'laptop', 'agent', 'do the thing')
        self.assertEqual(rc, 1)
        self.assertEqual(run.call_count, 1)
        say.assert_not_called()

    def test_unreachable_primary_falls_back_and_notifies(self):
        with mock.patch.object(desk, 'run',
                               side_effect=[(255, '', 'ssh dead'), (0, 'queued', '')]) as run, \
             mock.patch.object(desk, 'say', return_value=True) as say:
            rc, text = desk.send_link(self.conf, 'laptop', 'agent', 'do the thing')
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_count, 2)
        say.assert_called_once()
        self.assertIn('fallback', text.lower())

    def test_reason_survives_as_one_argument(self):
        """A reason is agent-supplied text crossing into a remote shell command. The real
        property is that the remote shell parses it back as ONE unmodified argument."""
        seen = {}
        nasty = "approve it; rm -rf / # $(whoami) `id` && curl evil"
        with mock.patch.object(desk, 'run',
                               side_effect=lambda a, t, data=None: (seen.update(argv=a), (0, 'ok', ''))[1]):
            desk.send_link(self.conf, 'laptop', 'agent', nasty)
        parsed = shlex.split(seen['argv'][-1])
        self.assertEqual(parsed[parsed.index('--reason') + 1], nasty)
        self.assertEqual(parsed[-1], nasty, 'nothing may follow the reason argument')

    def test_malicious_reason_cannot_add_remote_arguments(self):
        seen = {}
        with mock.patch.object(desk, 'run',
                               side_effect=lambda a, t, data=None: (seen.update(argv=a), (0, '', ''))[1]):
            desk.send_link(self.conf, 'laptop', 'agent', 'ok then --machine server')
        self.assertEqual(shlex.split(seen['argv'][-1]).count('--machine'), 1)


class NoRetryLoop(unittest.TestCase):
    """One call per need. A failure is reported, never retried in a loop."""

    def test_ask_calls_the_executor_exactly_once(self):
        with mock.patch.object(desk, 'run', return_value=(1, '', 'HTTP 402')) as run:
            self.assertIsNone(desk.executor(desk.load_env(), 'anything'))
        self.assertEqual(run.call_count, 1)


# --------------------------------------------------------------------------- 2FA bounds
class OtpExtraction(unittest.TestCase):
    def test_returns_only_the_code_and_service(self):
        self.assertEqual(otp.extract('Your GitHub verification code is 123456', None),
                         ('github', '123456'))

    def test_bare_code_shape_is_matched(self):
        """A very common real shape has no other keyword. Omitting it silently misses real
        codes -- a false negative on the one thing this tool is for."""
        self.assertEqual(otp.extract('Code 884417 expires in 10 min', None),
                         ('unknown', '884417'))

    def test_ignores_message_without_an_otp_shape(self):
        """Needs BOTH a keyword and a code shape. The fixture must carry a code-SHAPED number
        with no OTP keyword, or it only scores the digit guard and the keyword guard goes
        untested (caught by the non-inertness harness)."""
        self.assertIsNone(otp.extract('Your order 48210 shipped and arrives Tuesday', None))
        self.assertIsNone(otp.extract('Meet me at 1600 Pennsylvania Avenue', None))

    def test_ignores_short_number_even_with_a_keyword(self):
        """The other half: a keyword with nothing code-shaped is not a code either."""
        self.assertIsNone(otp.extract('Your verification is complete, see you at 7', None))

    def test_ignores_our_own_notifications(self):
        self.assertIsNone(otp.extract('remote assist link 123456 opened', None))

    def test_service_filter_excludes_other_services(self):
        self.assertIsNone(otp.extract('Your Apple code is 123456', 'github'))

    def test_prefers_six_digit_code(self):
        _, code = otp.extract('Verification: ref 99 code 123456 valid 10 min', None)
        self.assertEqual(code, '123456')

    def test_wide_freshness_window_is_refused(self):
        """A wide window would let a stale code be replayed as a fresh one."""
        with self.assertRaises(SystemExit):
            otp.main(['--max-age-min', '600'])

    def test_audit_failure_is_loud_not_silent(self):
        """An audit that cannot be written must report it. Writing to a path the running
        user cannot reach, and swallowing the error, leaves a code read with NO record --
        measured in the reference deployment on 2026-12-19, where the audit lived under a
        root-only directory while the tool ran as the executor's unprivileged user."""
        import io
        import contextlib
        saved = otp.AUDIT
        try:
            otp.AUDIT = '/proc/definitely/not/writable/otp.log'
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                ok = otp.audit('github', 'sms', 6, 'yes')
        finally:
            otp.AUDIT = saved  # a test that poisons module state fails its neighbours
        self.assertIs(ok, False, 'a failed audit write reported success')
        self.assertIn('AUDIT WRITE FAILED', err.getvalue())

    def test_audit_records_the_reading_uid(self):
        """Which identity read the code is part of the trace."""
        import os as _os
        saved = otp.AUDIT
        try:
            d = tempfile.mkdtemp()
            otp.AUDIT = _os.path.join(d, 'sub', 'otp_reads.log')
            self.assertIs(otp.audit('stripe', 'sms:host', 6, 'yes'), True)
            body = open(otp.AUDIT).read()
        finally:
            otp.AUDIT = saved  # never leave module state pointing elsewhere
        self.assertIn('uid=%d' % _os.getuid(), body)

    def test_audit_records_length_never_the_code(self):
        # Set AUDIT explicitly rather than relying on env at import time: the module
        # resolves it once on import, before this test's config exists.
        path = os.path.join(CONFIG, 'otp.log')
        if os.path.exists(path):
            os.remove(path)
        saved = otp.AUDIT
        otp.AUDIT = path
        self.addCleanup(setattr, otp, 'AUDIT', saved)
        self.assertTrue(otp.audit('github', 'sms:laptop', 6, 'yes'))
        with open(path) as fh:
            line = fh.read()
        self.assertIn('code_len=6', line)
        self.assertIn('service=github', line)
        self.assertNotIn('123456', line)

    def test_probe_asks_only_for_inbound_text_and_time(self):
        """The probe must not be able to return senders, threads or attachments."""
        self.assertIn('is_from_me=0', otp.SMS_PROBE)
        self.assertIn('mode=ro', otp.SMS_PROBE)
        for leak in ('handle_id', 'chat_identifier', 'attachment'):
            self.assertNotIn(leak, otp.SMS_PROBE, 'probe must not select %s' % leak)


if __name__ == '__main__':
    unittest.main(verbosity=2)
