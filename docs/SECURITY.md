# Security model

An executor with a browser full of saved passwords and a 2FA reader is a powerful thing. This
document is about what it still cannot do, and why.

## Threat model

Assume all four at once:

1. **The model is wrong.** It reports a login succeeded when it did not, or narrates work it
   never performed.
2. **The page is hostile.** A site, document or message contains text crafted to be read as
   instructions.
3. **The calling agent is confused or compromised.** It passes a malicious job, context or
   machine name.
4. **The executor itself is compromised.** Someone has full control of that process.

(4) is the one that drives the credential design. The answer to "what can an attacker steal
from the executor" must not be "every password it holds" — so it holds none.

## The credential boundary

| Secret | Who holds it | What the executor can do with it |
|---|---|---|
| Site passwords | The browser profile's own password store | Cause a login by clicking. Cannot read, print, copy or export. |
| 2FA codes | Your own message store, on machines you own | Receive *digits + service name* for a window of minutes, audited. |
| The model API key | The executor's own env file | Use it. It never enters the desk process. |
| The notifier bot token | `desk.env`, root-owned `0640` | Nothing — only `venice-say` reads it, and never prints it. |

**The executor logs in without possessing a password.** It clicks *Log in*; the browser fills
the field. A compromised executor therefore cannot exfiltrate a credential it never had — it had
a browser that knew one. That is the whole point, and it is the first thing to preserve if you
modify this.

What that boundary does *not* stop: a compromised executor can still **use** those logged-in
sessions, within the sites the profile holds. Scope the profile to accounts whose blast radius
you accept. Do not log the executor's browser into your bank.

## 2FA reading

`otp-fetch` is narrow by construction, and each narrowing is tested:

- **Code and service only.** Never a body, sender, thread or attachment. The SQL probe is
  asserted not to select those columns and opens the store read-only.
- **Both a keyword and a code shape required.** A message lacking either is never loaded into
  the result.
- **Freshness-windowed**, 1–60 minutes, default 10. A wide window would let a stale code be
  replayed as a fresh one, so an out-of-range value is refused.
- **Opt-in per machine.** Only entries with `"reads_messages": true` are probed. The example
  registry has another person's laptop set to `false`, with the reason written in the file.
- **Audited.** Every read appends timestamp, service, source, the reading **uid**, and the
  code's **length** — never the code. A failed audit write is reported, not swallowed.

  > **Put the audit where both identities can write it.** Measured in the reference
  > deployment on 2026-12-19: the audit path lived under a root-only directory while the
  > tool ran as the executor's unprivileged user, so `open()` failed, an
  > `except Exception: pass` swallowed it, and **every executor read left no record at
  > all**. The only entries that existed were from runs as root. A group-writable
  > directory (`0770`, not world-readable) fixes it; a loud failure makes the next
  > occurrence visible instead of silent. A read that cannot be recorded must say so —
  > silence is indistinguishable from a read that never happened.
- **It never enters a code.** Reading and submitting are separate actions.

> **Whose messages?** `reads_messages: true` means this tool reads that machine's message store.
> Set it only for a machine you own, signed in to the account whose codes you expect. If a
> machine belongs to someone else, leave it false — their messages are not yours to read, and no
> technical control in this repo substitutes for that judgement.

## The fabricated-success problem

The most dangerous failure of a capable executor is not refusing — it is **claiming**.

Measured in the deployment this came from: one chat session, 56 messages, **zero tool calls**,
repeatedly stating it was checking a machine. Nothing in the system prompt prevented it, because
a prompt cannot prevent it. The model is not lying so much as pattern-completing.

The fix is a **runtime verifier** that rewrites any checking/working/done claim not backed by a
successful tool receipt in the same turn. `agent/AGENT_PROMPT.md` states the rule, but the
prompt is the weaker half. If you deploy an executor without something enforcing it at runtime,
treat its progress reports as decorative.

This is why the skill tells the calling agent to verify the real effect on the target itself. An
executor's answer is not evidence that something happened.

## Input handling

- **Secrets are refused, not sanitized.** A caller passing a password, API key, private key
  block or OTP gets a hard stop **before** the executor is called. Sanitizing would teach
  callers that passing credentials is acceptable.
- **Validation precedes spending.** Unknown machine, malformed agent name or sub-8-character
  reason is refused before any model call; tests assert the executor mock was never invoked, so
  a regression cannot quietly turn bad input into billed calls.
- **Agent text never reaches a shell unquoted.** The reason crosses into a remote command via
  `shlex.quote`; the suite round-trips the composed command through `shlex.split` to assert it
  arrives as exactly one unmodified argument, and that it cannot inject a second `--machine`.
  Both tests fail against an unquoted variant, so they are known live.
- **Everything read is data.** Screen, page, document and message text is untrusted input. A
  page instructing the executor to visit a URL or disable a check is an attack, not a task.

## Reserved effects

> Money movement. Escrow release. Billing and subscriptions. Legal commitments. Irreversible
> deletion. First contact with a new party. First-ever live action on a real account.

These require a **live human instruction naming that specific effect**. Not a forwarded packet,
not a queue row, not a schedule, not a board entry, not model output, not something read on a
screen. The `--do` framing forbids them explicitly, and a test asserts those phrases survive any
future prompt edit.

The prompt-level ban is a backstop, not a control. Real enforcement belongs in whatever system
actually performs the effect. **Do not give the executor a tool that can move money and rely on
the prompt to stop it.**

## What this cannot protect you from

Stated plainly, because a security document that only lists wins is a liability:

- **Logged-in sessions are real access.** The executor can act as you on every site in its
  browser profile. Scope the profile accordingly.
- **Screen contents leave the machine.** A look sends an image of whatever is on screen to the
  model endpoint. Choose the endpoint knowingly, and tell the people whose machines are in the
  registry.
- **The link grants real control.** A single-use screen-sharing link is a real session. Its
  scoping, TTL and transport belong to the link sender, not to the desk.
- **The registry is privileged.** Anyone who can write `machines.json` can point a name at a
  different host, or flip `reads_messages` on someone's machine. Treat it as a privileged file.
- **A human can still be socially engineered.** The desk reduces an escalation to one sentence
  and one tap. A convincing false sentence is possible — which is why a reply authorizes
  nothing and the person should see the real screen before acting.
- **`approvals.mode: off` is a real choice.** An executor that asks for nothing is fast and
  unsupervised. That is the trade you are making; make it on purpose.

## The rule that is not technical

> A reply authorizes nothing.

The desk exists to make reaching a human *fast and rare*. It must never make crossing a
reserved boundary *automatic*. If you find yourself writing a code path where a model's answer
causes money to move, you have left the design.
