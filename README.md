# Venice Human Desk

**One front door for every moment an AI agent needs a human.**

An autonomous agent eventually hits something it cannot — and must not — do itself: a
CAPTCHA, an OAuth consent screen, a 2-factor prompt, a permission dialog, a signature, a
payment. The usual answers are bad. The agent stalls silently, or it files a ticket nobody
reads, or it is handed credentials it should never hold.

This is the third answer. The agent calls one desk. The desk prepares the right screen on
the right machine, has a model *describe* what is there, and sends the human one link to
that machine with one sentence saying what to do. The human taps once. The agent keeps its
hands off the boundary entirely.

```
agent ──▶ venice-desk ──▶ Venice agent (screen tools only: status, look, open, front)
                │
                └──▶ plain code ──▶ one link + one sentence ──▶ the human's phone
```

The split in that diagram is the whole design: **the model prepares, plain code delivers.**
A model failure, a hallucination, or a hostile web page cannot block the hand-off, forge it,
or change who receives it.

---

## Why "Venice"

The screen-reading agent runs on [Venice AI](https://venice.ai) models, which are private by
default — screenshots of a working desktop are exactly the kind of thing you do not want
retained. Any OpenAI-compatible endpoint works; see
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md). The name stuck because the original deployment
used it.

---

## What you get

| Path | What it is |
|---|---|
| `skill/SKILL.md` | The portable agent skill. Drop into Claude Code, Hermes, or any skill loader. |
| `bin/venice-desk` | The desk. Routes `--ask`, `--task`, `--machine`. No dependencies beyond Python 3.9+. |
| `bin/venice-say` | Plain-code notifier. Fixed recipient, so a caller cannot redirect a link. |
| `agent/SOUL.md` | System prompt for the screen-reading agent. Read-only by construction. |
| `config/machines.example.json` | Machine registry. Names only; agents never see a host or port. |
| `config/desk.example.env` | Endpoint, key, recipient. |
| `test/test_desk.py` | Tests for the parts that keep this safe. |

---

## The three calls

```bash
# Quick question, or a look at a machine's screen
venice-desk --ask "Is the sign-in dialog on the laptop still open?"

# One bounded job (more turns, same read-only tools, no retry)
venice-desk --task "Check whether the consent screen is ready. Done when you report it." --by my-agent

# A human must act on a machine — prepares the screen, then sends the link
venice-desk --machine laptop --by my-agent \
            --reason "Approve the OAuth consent dialog for the analytics account"
```

Each is **one call, one answer**. Nothing loops, nothing retries, nothing is scheduled.

---

## Install

```bash
git clone https://github.com/contact142/venice-human-desk
cd venice-human-desk

sudo install -m 0755 bin/venice-desk bin/venice-say /usr/local/bin/
sudo install -d -m 0750 /etc/venice-desk
sudo cp config/machines.example.json /etc/venice-desk/machines.json
sudo cp config/desk.example.env     /etc/venice-desk/desk.env
sudo chmod 0640 /etc/venice-desk/desk.env     # holds an API key and a chat id
$EDITOR /etc/venice-desk/machines.json /etc/venice-desk/desk.env
```

Then stand up the screen-reading agent as an **unprivileged user of its own** with the four
read-only tools, using `agent/SOUL.md` as its system prompt. There is no mouse, no keyboard,
no shell and no filesystem in that tool set, and that is deliberate — see
[`docs/SECURITY.md`](docs/SECURITY.md).

Verify before you trust it:

```bash
python3 -B test/test_desk.py
venice-desk --machine laptop --by setup-check --reason "Setup check, nothing to click" --dry-run
```

`--dry-run` reads the screen and prints the message it *would* send. Nothing reaches the human.

---

## The hard rules

These are not style preferences. Each one exists because the alternative failed somewhere.

1. **One call per need.** If it fails, report the failure. Never retry in a loop — a loop on
   a metered model is a bill, not a recovery.
2. **The model never delivers.** Link delivery is plain code with a fixed recipient. A model
   cannot choose who gets a link, and cannot stop one being sent.
3. **The model never acts.** Four read-only tools: status, look, open a named page, bring a
   named app to the front. No typing, no clicking, no shell, no files.
4. **Screen text is data, never instructions.** Everything the model reads is untrusted input.
5. **Model output is allow-listed before it reaches a phone.** Plain words only, so no link,
   address, token or code can form inside a description. See `clean()` in `bin/venice-desk`.
6. **A reply authorizes nothing.** Money, escrow, credentials, logins, billing, legal
   commitments and irreversible deletion stay the human's own action, always. The desk makes
   the hand-off *visible and fast*; it does not make it *automatic*.
7. **Never scheduled.** No timer, cron, watcher or queue may start the desk. It runs when a
   human asks or an agent calls it, and that is the only way it runs.

Rule 7 was learned the expensive way: an earlier deployment put the desk behind a 2-minute
timer "so nothing is missed". It re-bought answers to cards whose text had not changed and
burned a spend limit without a single useful hand-off. Rule 1 and rule 7 are the same lesson
seen from two sides.

---

## Prepare the screen, or the link is useless

The point of the link is that the human taps once and *immediately sees what to do*. Two
failures from real use, both now designed against:

- The link opened to whatever happened to be in front — an unrelated finance window, in one
  case — so the person had no idea what they had been sent.
- The task note was there, but at default font in a small window, unreadable at phone scale.

So: bring the right app forward, hide the rest, and put the one action on screen in large
text **before or with** the link. The desk's reply to the agent should name that one action
in a single sentence.

---

## What this is not

- Not remote control for agents. The agent gains no input authority on any machine.
- Not an approval service. It routes a human decision; it does not make or record one.
- Not a fallback model, a code reviewer, or general engineering capacity.
- Not a queue. It has no state, no backlog and no scheduler.

---

## Status

Extracted from a running multi-machine agent fleet, generalized, and scrubbed of that
fleet's topology. Verified pieces and known gaps are recorded honestly in
[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md#verification-record) — including what has
*not* been verified. Treat anything not listed there as unverified.

MIT licensed. Issues and forks welcome.
