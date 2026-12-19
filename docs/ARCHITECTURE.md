# Architecture

## The split that matters

```
  calling agent
       │
       │  venice-desk --machine laptop --by my-agent --reason "..."
       ▼
  ┌──────────────────────────────────────────────────────────────┐
  │ venice-desk  (plain Python, no model)                         │
  │  1. validate: known machine? plain agent name? real sentence? │
  │  2. ask the screen-reading agent to PREPARE and LOOK          │
  │  3. allow-list its answer down to plain words                 │
  │  4. SEND the link itself — code, not the model                │
  └──────────────────────────────────────────────────────────────┘
       │                                   │
       │ runuser, clean env                │ ssh, fixed recipient
       ▼                                   ▼
  screen-reading agent              link sender ──▶ the human's phone
  (4 read-only tools)
```

Step 2 and step 4 are deliberately on opposite sides of a wall. A model decides **nothing**
about delivery: not whether a link is sent, not who receives it, not what it contains beyond a
sanitized description. That is why a hallucination, a prompt injection on a web page, or a
dead model degrades the hand-off instead of breaking or hijacking it.

## Components

### `bin/venice-desk`

Stateless. No database, no queue, no scheduler. Every invocation is independent and
terminates. Three modes:

| Mode | Turns | Tools | Sends anything? |
|---|---|---|---|
| `--ask` | 1 | read-only | no |
| `--task` | up to 30 | the same read-only set | no |
| `--machine` | 1 | read-only | yes — one link, by code |

`--task` gets more turns and more time. It does **not** get more tools. That asymmetry is the
point: a longer job is still a job that cannot touch a shell, a file or an input device.

### The screen-reading agent

Runs as its own unprivileged OS user, in its own agent home, with its own API key. The desk
invokes it through `runuser` with `env -i` and a minimal `PATH`, and the agent's key is sourced
inside that shell — so the key never passes through the desk process and never appears in the
desk's environment or output.

Four tools, all read-only:

- `fleet_status` — is the machine reachable?
- `look` — describe what is on screen
- `open_page` — open a page the *request itself named*
- `bring_to_front` — raise an app the *request itself named*

No shell. No filesystem. No mouse. No keyboard. The system prompt is
[`agent/AGENT_PROMPT.md`](../agent/AGENT_PROMPT.md).

### The link sender

Creates a single-use, network-scoped link to one machine's screen and messages the human. The
desk treats it as an external command with a simple contract:

```
<LINK_SENDER_CMD> --machine M --by AGENT --reason "R"
```

Exit codes are interpreted, and the interpretation is load-bearing:

| rc | Meaning | Desk behaviour |
|---|---|---|
| `0` | link sent | done, no further message |
| `255`, `124` | host unreachable / timeout | try the fallback sender, then notify directly |
| anything else | the sender **ran** and failed on its own terms | report it; **do not** fall back |

That last row prevents a duplicate message. A sender that ran and failed has already told the
human in its own way; sending again would be noise. `test_primary_ran_and_failed_is_not_retried_on_fallback`
locks this in.

### `bin/venice-say`

Last resort when no link can exist — a headless machine, or both senders unreachable. The
recipient is **fixed in configuration**, not passed by the caller, so no caller can redirect a
hand-off to a different person. Exception text is reduced to its type, because an HTTP error
from a bot API can carry the token-bearing URL.

## Model endpoint

Any OpenAI-compatible endpoint. The reference deployment uses Venice AI models because
screenshots of a working desktop are not something you want retained, and because they were
reachable through an existing router. Nothing in the desk depends on that choice — point
`AGENT_HERMES_BIN` at an agent configured for your own endpoint.

**Cost shape:** one screen look is roughly 2,000 input tokens and 100 output tokens. At that
size, the thing that costs money is not a single call, it is a loop. Hence rule 1 (one call per
need) and rule 7 (never scheduled). An earlier deployment put the desk behind a 2-minute timer
and burned a spend limit re-buying answers to unchanged inputs, with no useful hand-off to
show for it. `HTTP 402` from the upstream means the key's spend limit, and only the account
owner can raise it.

## Verification record

Honest status. **Treat anything not listed here as unverified.**

Verified in this repository:

- `python3 -B test/test_desk.py` — 20 of 20 pass.
- The two injection tests are **non-inert**: both fail against a variant of `send_link` that
  joins the reason without `shlex.quote`, and pass against the real implementation. A test
  that passes on broken code proves nothing, so this was measured rather than assumed.
- The output allow-list (`clean`) strips URLs, digits, `@` and `/`, so no link, address,
  one-time code or account number can form inside a model-written description.
- An unknown machine name, a malformed agent name, or a reason under 8 characters is refused
  **before** the model is called — asserted by `self.assertEqual(self.calls, [])`, so a
  validation regression cannot silently start costing money.
- A machine with `has_screen: false` produces no link and still notifies the human.
- `--dry-run` calls neither `send_link` nor `say`.
- A registry key that is not a plain lowercase name (e.g. `../etc/passwd`) is rejected at load.

Verified in the originating deployment, carried over as design rather than as a claim about
this code:

- Read-only tool restriction held under live use across five machines.
- A single-use link completed a real screen-sharing login from a phone.
- A model failure did not block a hand-off.
- A metered-model timer loop caused real waste — the origin of rules 1 and 7.

Not verified here:

- End-to-end delivery with a real link sender (the sender is out of scope for this repo; the
  desk only holds its contract).
- Behaviour against any specific upstream model endpoint.
- Anything about a particular operating system's screen-capture or window-raising behaviour.

## Prior art and boundaries

This is not remote control for agents, an approval workflow, or a task queue. It is one narrow
thing: converting *"an agent is stuck on something only a human may do"* into *"a human got one
link and one sentence."* Approval records, audit workflows and task tracking belong in whatever
system you already use for them.
