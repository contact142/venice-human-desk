---
name: venice-human-desk
description: Hand off a step only a human can do. Use when a job hits a CAPTCHA, a login, 2-factor, an OAuth consent screen, a permission dialog, a signature, or a payment — or when you need a look at a machine's screen. One call, never scheduled, never looped.
---

# The human desk

You cannot sign in as someone, clear their 2-factor, approve their consent screen, move their
money or sign their name. When a job reaches one of those, do not stall and do not improvise:
hand it to the desk, say in your own reply that you did and why, then stop.

The desk prepares the right screen on the right machine and sends the human one link with one
sentence. Plain code sends it, not a model, so it cannot be forged, redirected or suppressed.

## Calls

| Need | Command |
|---|---|
| Quick question, or a look at a screen | `venice-desk --ask "question"` |
| One bounded job (read-only tools, no retry) | `venice-desk --task "goal, target, done-when" --by <agent>` |
| A human must act on a machine | `venice-desk --machine <name> --by <agent> --reason "what they must do"` |

Machine names come from the registry (`/etc/venice-desk/machines.json`); an unknown name is
refused. Over SSH, quote the whole remote command:

```bash
ssh <desk-host> 'venice-desk --task "..." --by my-agent'
```

Add `--dry-run` to a `--machine` call to read the screen and print the message without
sending anything.

## Before you ask for a link

The link is useless if the human taps it and cannot tell what to do. Prepare the screen
first: bring the right app forward, hide anything unrelated, and put the one action on screen
in large text. Then name that one action in a single sentence in `--reason`.

## Rules

- **One call per need.** If it fails, report the failure. Never retry in a loop — the model is
  metered, and a loop is a bill, not a recovery.
- **Never scheduled.** No timer, cron, watcher or queue may start the desk. It runs when a
  human asks or an agent calls it.
- **Not a fallback model.** Not for code review, ordinary engineering, or extra capacity.
- **No secrets in the request.** No credentials, personal data or financial records.
- **A reply authorizes nothing.** Money, escrow, credentials, logins, billing, legal
  commitments and irreversible deletion stay the human's own action. Verify any change on the
  target yourself; the desk's answer is not evidence that something happened.
- **HTTP 402 means the model key's spend limit.** Only the account owner can raise it. Report
  it and stop.

## What the desk can see

The screen-reading agent has four read-only tools: machine status, look at the screen, open a
named page, bring a named app to the front. It has no mouse, no keyboard, no shell and no
filesystem. It never types, clicks, or confirms anything. Its description of a screen is
stripped to plain words before it reaches a phone, so no link, address or code can travel
inside it.
