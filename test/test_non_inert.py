#!/usr/bin/env python3
"""Non-inertness harness: a test that passes on broken code proves nothing.

For each safety guard, break exactly that guard in an isolated copy and require the matching
test(s) to FAIL. A guard whose test still passes when the guard is gone is inert and must be
reported, not shipped.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

SRC = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(SRC)  # repo root

# (label, file, exact anchor, broken replacement, test selector that MUST fail)
ARMS = [
    ('secret refusal removed', 'bin/venice-desk',
     "    for name, pattern in SECRET_SHAPES:\n        if pattern.search(text or ''):",
     "    for name, pattern in []:\n        if pattern.search(text or ''):",
     'SecretRefusal'),

    ('QUESTION detection removed', 'bin/venice-desk',
     "    question = QUESTION_LINE.search(answer)",
     "    question = None",
     'QuestionLoop.test_question_returns_distinct_rc'),

    ('screen path given full tools', 'bin/venice-desk',
     "        toolsets = conf.get('SCREEN_TOOLSETS', 'fleet_hands')",
     "        toolsets = conf.get('EXECUTOR_TOOLSETS', 'fleet_hands')",
     'Toolsets.test_screen_path_is_read_only'),

    ('reason no longer shell-quoted', 'bin/venice-desk',
     "    args = ' '.join(['--machine', shlex.quote(machine), '--by', shlex.quote(by),\n"
     "                     '--reason', shlex.quote(reason)])",
     "    args = ' '.join(['--machine', machine, '--by', by, '--reason', reason])",
     'Delivery.test_reason_survives_as_one_argument'),

    ('fallback fires even when sender really ran', 'bin/venice-desk',
     "        if rc not in (255, 124):",
     "        if False:",
     'Delivery.test_primary_ran_and_failed_is_not_retried_on_fallback'),

    ('phone allow-list removed', 'bin/venice-desk',
     '    return \' \'.join(re.sub(r"[^A-Za-z ,\'()-]", \' \', str(text or \'\')).split())[:limit]',
     "    return str(text or '')[:limit]",
     'Clean'),

    ('message reading no longer opt-in', 'bin/otp-fetch',
     "            if isinstance(entry, dict) and entry.get('reads_messages') is True]",
     "            if isinstance(entry, dict)]",
     'Registry.test_message_reading_is_opt_in_per_machine'),

    ('freshness window unbounded', 'bin/otp-fetch',
     "    if args.max_age_min < 1 or args.max_age_min > 60:",
     "    if False:",
     'OtpExtraction.test_wide_freshness_window_is_refused'),

    ('OTP shape requirement dropped', 'bin/otp-fetch',
     "    if not (KW.search(text) and CODE.search(text)):",
     "    if not CODE.search(text):",
     'OtpExtraction.test_ignores_message_without_an_otp_shape'),

    ('audit failure swallowed silently', 'bin/otp-fetch',
     '''        print("otp-fetch: AUDIT WRITE FAILED (%s: %s); this read is unrecorded"
              % (type(e).__name__, str(e)[:120]), file=sys.stderr)
        return False''',
     '        return True  # broken: silent',
     'OtpExtraction.test_audit_failure_is_loud_not_silent'),
    ('audit omits the reading uid', 'bin/otp-fetch',
     "found, os.getuid())", "found, 0)",
     'OtpExtraction.test_audit_records_the_reading_uid'),
    ('audit writes the code itself', 'bin/otp-fetch',
     "service, source, code_len,\n        found, os.getuid())",
     "service, source, '123456',\n        found, os.getuid())",
     'OtpExtraction.test_audit_records_length_never_the_code'),
]


def run_suite(root, selector):
    proc = subprocess.run([sys.executable, '-B', 'test/test_desk.py', selector],
                          cwd=root, capture_output=True, text=True, timeout=180)
    return proc.returncode, (proc.stdout + proc.stderr)


def main():
    # Baseline: everything must pass on the real code.
    rc, out = run_suite(SRC, 'test_desk' if False else '')
    proc = subprocess.run([sys.executable, '-B', 'test/test_desk.py'], cwd=SRC,
                          capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        print('BASELINE FAILED on real code; fix that first')
        print((proc.stdout + proc.stderr)[-2000:])
        return 2
    print('baseline: real code passes the full suite')

    inert = []
    for label, rel, anchor, broken, selector in ARMS:
        work = tempfile.mkdtemp(prefix='ni-')
        try:
            shutil.copytree(SRC, os.path.join(work, 'r'),
                            ignore=shutil.ignore_patterns('.git', '__pycache__'))
            root = os.path.join(work, 'r')
            path = os.path.join(root, rel)
            with open(path) as fh:
                text = fh.read()
            if text.count(anchor) != 1:
                print('ARM SKIPPED (anchor matched %d times): %s' % (text.count(anchor), label))
                inert.append(label + ' [anchor not unique]')
                continue
            with open(path, 'w') as fh:
                fh.write(text.replace(anchor, broken))

            rc, out = run_suite(root, selector)
            if rc == 0:
                print('INERT  %-44s -> test still passed with the guard removed' % label)
                inert.append(label)
            else:
                print('live   %-44s -> %s fails without it' % (label, selector))
        finally:
            shutil.rmtree(work, ignore_errors=True)

    print()
    if inert:
        print('%d INERT GUARD(S): %s' % (len(inert), '; '.join(inert)))
        return 2
    print('all %d guards proven live' % len(ARMS))
    return 0


if __name__ == '__main__':
    sys.exit(main())
