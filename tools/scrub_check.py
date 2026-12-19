#!/usr/bin/env python3
"""Pre-publication scrub gate.

Refuses to pass if any private fleet detail from the originating deployment survives in the
repo. Run before every push. Exit 0 = clean, 2 = findings.

This is deliberately noisy about false positives: a finding must be explained, not waived.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Each rule: (name, compiled pattern). Patterns describe the ORIGINATING deployment's private
# details. None of these may appear in a public repo.
RULES = [
    ('tailnet/private IPv4', re.compile(r'\b(100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}'
                                        r'|192\.168\.\d{1,3}\.\d{1,3}'
                                        r'|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b')),
    ('real person name', re.compile(r'\b(Derek|Kendra|Anson|Casey|Spivey|Maddox|Lofton|Keene)\b')),
    ('real machine name', re.compile(r'\b(derek-macbook|kendra-air|kendra-mac|anson-mac|'
                                     r'ansons-macbook-pro|eugenes-m4|hostinger|prometheus|avara|'
                                     r'srv1650684)\b', re.I)),
    ('real bot handle / chat id', re.compile(r'(@avara_monitor_bot|@Avara_HermesBot|8348434153|'
                                            r'8614297541)')),
    ('real tailnet domain', re.compile(r'tail[0-9a-f]{6,}\.ts\.net')),
    ('private home path', re.compile(r'/(Users/Derek|home/derek|home/hermes|root/\.hermes|'
                                     r'opt/data|docker/hermes)\b')),
    ('fleet-internal project name', re.compile(r'\b(haveno|kraken|avirasphere|dykes|omniroute|'
                                               r'drgb|herdr|cockpit|operator-brain|monero|xmr)\b',
                                               re.I)),
    ('api key or token literal', re.compile(r'\b(sk-[A-Za-z0-9]{12,}|ghp_[A-Za-z0-9]{20,}|'
                                            r'gho_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,}|'
                                            r'\d{9,10}:AA[A-Za-z0-9_-]{30,})')),
    ('private key block', re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----')),
    ('assigned secret literal', re.compile(r'(?i)\b(password|passwd|secret|api[_-]?key|token)\s*'
                                           r'[=:]\s*["\']?[A-Za-z0-9/+_-]{16,}')),
]

SKIP_DIRS = {'.git', '__pycache__', '.venv', 'venv', 'node_modules'}
# The scrubber itself necessarily contains the patterns it hunts for.
SKIP_FILES = {os.path.join('tools', 'scrub_check.py')}
# Per-rule exemptions, each with a stated reason. An exemption is narrow by file AND by rule;
# it never waives a whole file.
EXEMPT = {
    # The copyright holder's own name belongs in the licence notice by design.
    ('LICENSE', 'real person name'),
    # The secret-refusal tests must contain credential-SHAPED fixtures to prove the desk
    # refuses them. These are synthetic strings that authenticate nothing. Narrow by file AND
    # rule, so a genuine leak of any other class in this same file still fails the gate.
    (os.path.join('test', 'test_desk.py'), 'api key or token literal'),
    (os.path.join('test', 'test_desk.py'), 'private key block'),
    (os.path.join('test', 'test_desk.py'), 'assigned secret literal'),
    # The non-inertness harness quotes those same fixtures when breaking the guard.
    (os.path.join('test', 'test_non_inert.py'), 'assigned secret literal'),
}


def files():
    for base, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in sorted(names):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, ROOT)
            if rel in SKIP_FILES:
                continue
            yield rel, path


def main():
    findings = []
    scanned = 0
    for rel, path in files():
        try:
            with open(path, encoding='utf-8', errors='replace') as handle:
                lines = handle.readlines()
        except OSError as exc:
            findings.append((rel, 0, 'unreadable', type(exc).__name__))
            continue
        scanned += 1
        for number, line in enumerate(lines, 1):
            for name, pattern in RULES:
                if (rel, name) in EXEMPT:
                    continue
                match = pattern.search(line)
                if match:
                    findings.append((rel, number, name, match.group(0)[:60]))

    print('scrub: scanned %d files' % scanned)
    if not findings:
        print('scrub: CLEAN — no private fleet detail found')
        return 0
    print('scrub: %d FINDING(S) — publication refused' % len(findings))
    for rel, number, name, snippet in findings:
        print('  %s:%s  %s  -> %r' % (rel, number, name, snippet))
    return 2


if __name__ == '__main__':
    sys.exit(main())
