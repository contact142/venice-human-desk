# Architecture

## The shape

```
  calling agent ─────────────────────────── has the context, holds the answers
        │  ▲
        │  │  QUESTION: which account?
        ▼  │
  ┌───────────────────────────────────────────────────────────────────┐
  │ venice-desk  (plain Python, no model)                             │
  │   --ask      read-only screen tools, one turn                     │
  │   --do       full executor toolsets, up to 30 turns  ◀── main path │
  │   --machine  screen check, then a link to a human    ◀── fallback  │
  └───────────────────────────────────────────────────────────────────┘
        │                        │                       │
        ▼                        ▼                       ▼
  executor agent            otp-fetch               link sender
  browser w/ saved          code + service           one single-use link
  passwords, 2FA,           only, windowed,          to one machine
  screen, shell             audited
```

`--do` is the main path. `--machine` is the exception. Getting that backwards — treating every
login as something to route to a person — is the single most common way to build this wrong,
and it is what the first version of this repo did.

## Components

### `bin/venice-desk`

Stateless. No database, no queue, no scheduler. Every invocation terminates.

| Mode | Turns | Tools | Phone-facing? |
|---|---|---|---|
| `--ask` | 1 | `SCREEN_TOOLSETS` (read-only) | no |
| `--do` | up to 30 | `EXECUTOR_TOOLSETS` (browser, 2FA, shell, files) | no |
| `--machine` | 1 | `SCREEN_TOOLSETS` (read-only) | **yes** |

Only `--machine` output crosses to a human's phone, so only `--machine` output is allow-listed
down to plain words. `--ask` and `--do` return full detail to the **calling agent**, which is an
agent, not a phone, and which needs real information to decide what happens next. Applying the
phone allow-list to `--do` would destroy exactly the evidence the caller must verify.

### The executor

Runs as its own unprivileged OS user, in its own agent home, with its own browser profile and
its own API key. The desk invokes it through `runuser` with `env -i` and a minimal `PATH`; the
key is sourced inside that shell, so it never passes through the desk process.

**Login without credentials.** The browser profile already holds the passwords. The executor
clicks *Log in* and the browser fills the field. It never reads, prints, copies or exports a
stored password — it does not need one, and never has one to leak.

**The pairing.** `--do` wraps the job in framing that forbids guessing and requires a
`QUESTION:` line instead. The desk detects that line and returns **rc 3** — distinct from
success (0) and failure (1) — so a caller can branch on "it needs an answer" without parsing
prose. The calling agent answers by re-calling with the answer appended to `--context`.

An executor that guesses rather than asks is the dangerous failure here, because the job
*completes* — against the wrong account, in the wrong environment. A stall is visible; a
confident wrong success is not.

### `bin/otp-fetch`

Reads a fresh 2FA code from the message store of machines explicitly marked
`"reads_messages": true`. Returns the digits and the service name. Not the body, not the
sender, not the thread.

Two bug fixes in it were paid for in real false negatives and are preserved as comments:

- **Bare `code` must be a keyword.** A very common real shape is just
  `Code 884417 expires in 10 min` — no other keyword at all. Omitting that pattern silently
  misses real codes, failing at the one thing the tool exists for. The digit-shape requirement
  plus the self-notification exclusion carry the filtering weight instead.
- **An unreachable host is not "no code".** Because callers treat empty output as *no code*, a
  name or route error would silently report NO CODE while a real code existed. The error is
  surfaced explicitly instead.

Both are now covered by tests, and both tests are proven non-inert.

### The link sender

Creates a single-use, network-scoped link to one machine's screen and messages the human. The
desk treats it as an external command with a simple contract:

```
<LINK_SENDER_CMD> --machine M --by AGENT --reason "R"
```

Exit-code interpretation is load-bearing:

| rc | Meaning | Desk behaviour |
|---|---|---|
| `0` | link sent | done, no further message |
| `255`, `124` | host unreachable / timeout | try the fallback sender, then notify directly |
| anything else | the sender **ran** and failed on its own terms | report it; **do not** fall back |

The last row prevents a duplicate message: a sender that ran and failed has already told the
human in its own way.

### `bin/venice-say`

Last resort when no link can exist. The recipient is **fixed in configuration**, not passed by
the caller, so no caller can redirect an escalation to a different person. Exception text is
reduced to its type, because an HTTP error from a bot API can carry the token-bearing URL.

## Model endpoint

Any OpenAI-compatible endpoint. The reference deployment uses Venice AI models — screenshots of
a working desktop and the contents of logged-in sessions are not things you want retained.
Nothing in the desk depends on that choice.

**Cost shape:** one screen look is roughly 2,000 input and 100 output tokens. A `--do` run with
30 turns is far larger. What costs money is not a call, it is a loop — hence one call per need
and never on a timer. `HTTP 402` upstream means the key's spend limit; only the account owner
can raise it.

## Verification record

Honest status. **Treat anything not listed here as unverified.**

Verified in this repository:

- `python3 -B test/test_desk.py` — **43 of 43 pass.**
- `python3 -B test/test_non_inert.py` — **all 10 safety guards proven live.** Each guard is
  removed in an isolated copy and the matching test is required to fail. This caught a real
  inert test: the "ignores a non-OTP message" fixture used *"Dinner at 7 tonight"*, where `7`
  is not code-shaped, so it passed even with the keyword requirement deleted — it was scoring
  the digit guard and leaving the keyword guard untested. Fixed with a fixture carrying a
  code-shaped number and no keyword.
- A caller passing a password, API key, private key block or OTP is **refused before the
  executor is called** — asserted by checking the executor mock was never invoked.
- `--do` receives `EXECUTOR_TOOLSETS`; the phone-facing screen path receives only
  `SCREEN_TOOLSETS` and is asserted to contain no browser and no terminal.
- A `QUESTION:` reply returns rc 3, a plain completion rc 0, an unreachable executor rc 1.
- The `--do` framing is asserted to still carry: the no-guessing rule, the `QUESTION:`
  mechanism, "do NOT ask a human", the no-stored-password rule, the reserved-effects list, and
  the screen-text-is-data rule — so a future prompt edit cannot silently drop one.
- Agent-supplied text crossing into a remote shell round-trips through `shlex.split` as exactly
  one unmodified argument, including against `; rm -rf /`, `$(whoami)`, backticks and `&&`, and
  cannot inject a second `--machine`.
- `otp-fetch` probes only machines with `reads_messages: true`; the example second-person
  machine is asserted excluded. The window is bounded to 1–60 minutes. The audit records code
  *length* and never the code. The SQL probe is asserted to select no sender, thread or
  attachment column, and to open the store read-only.
- An unknown machine, malformed agent name or sub-8-character reason is refused before any
  model call.
- `tools/scrub_check.py` reports clean, and is itself proven live by catching a planted leak.

Verified in the originating deployment, carried over as design rather than as a claim about
this code:

- An executor with real tools narrating work it never did: one session, 56 messages, **zero
  tool calls**, repeatedly stating it was checking a machine. This is why rule 3 demands a
  runtime verifier rather than a prompt instruction.
- A metered-model timer loop re-buying answers to unchanged inputs until the key hit its spend
  limit — the origin of the one-call and never-scheduled rules.
- A link opening onto an unrelated window, and a task note unreadable at phone scale — the
  origin of the prepare-the-screen rule.
- 2FA codes successfully read from a real message store across multiple owned machines.

Not verified here:

- End-to-end `--do` against a real site with a real browser profile. The executor is configured,
  not shipped, by this repo.
- Behaviour against any specific upstream model endpoint.
- Any particular operating system's screen-capture or window-raising behaviour.
- `otp-fetch` against a mail source. The shipped probe reads a message store only; a mail
  branch is a plausible addition and is **not** implemented.

## Prior art and boundaries

Not remote control for agents, not an approval workflow, not a task queue. It is one narrow
thing: letting a blocked agent get past a login, and reaching a person only when no agent can.
Approval records, audit workflows and task tracking belong in whatever system you already have.
