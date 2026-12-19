# Security model

The desk exists to sit *next to* a trust boundary without crossing it. Everything below is a
restriction, not a feature.

## Threat model

Assume all three of these at once:

1. **The model is wrong.** It hallucinates a screen that is not there, or reports a step ready
   when it is not.
2. **The screen is hostile.** A web page, a document or a window title contains text crafted to
   be read as instructions.
3. **The calling agent is confused or compromised.** It passes a machine name, a reason, or a
   job description that is actively malicious.

The design does not try to prevent (1) or (2). It makes them **non-fatal**, by ensuring nothing
the model says can cause an effect.

## Boundaries

### The model cannot act

Four read-only tools: status, look, open a named page, raise a named app. No shell, no
filesystem, no mouse, no keyboard. The agent runs as its own unprivileged OS user, so even a
total prompt compromise yields a process that can describe screens and nothing else.

> Adding a shell, file or input tool to `AGENT_TOOLSETS` defeats the entire model. If you need
> an agent that can type, that is a different tool with a different risk profile — do not make
> it this one.

### The model cannot deliver

Link delivery is plain code with a recipient fixed in configuration. Consequences:

- A model cannot choose **who** receives a hand-off.
- A model cannot **suppress** a hand-off by failing or refusing.
- A model cannot **forge** a hand-off, because it has no sender.
- A compromised screen cannot redirect a link, because the recipient is not derived from
  anything the model saw.

### Model output is allow-listed before it reaches a human

`clean()` reduces a description to plain words only: letters, spaces, commas, apostrophes,
parentheses, hyphens. Everything else becomes whitespace. So a description physically cannot
carry:

| Attack | Blocked because |
|---|---|
| `https://evil.example/pay` | `:`, `/`, `.` removed |
| `Your code is 482915` | digits removed |
| `send to attacker@example.org` | `@` and `.` removed |
| any wallet address, IBAN or token | digits and punctuation removed |

The trade-off is accepted knowingly: a legitimate URL also cannot be relayed. The desk's job is
to say *what is on screen*, not to hand over its contents.

### Agent input is validated before anything costs money

Order of operations in a `--machine` call:

1. Machine must exist in the registry — agents name machines, never hosts or ports.
2. Agent name must match `[A-Za-z0-9_.:/@-]{2,64}`.
3. Reason must be at least 8 characters after whitespace collapse.
4. *Only then* is the model invoked.

Tests assert the model is **not** called when validation fails, so a regression here cannot
quietly turn malformed input into billed calls.

### Agent text never reaches a shell unquoted

The reason crosses into a remote command. It is passed through `shlex.quote`, and the test
suite round-trips the composed command through `shlex.split` to assert the reason arrives as
exactly one unmodified argument — including against `; rm -rf /`, `$(whoami)`, backticks and
`&&`. A second test asserts a reason cannot inject a second `--machine`. Both fail against an
unquoted variant, so they are known to be live.

### Secrets

- The agent's API key lives in **its own** home env file and is sourced inside the agent's own
  shell under `env -i`. It never enters the desk process.
- `desk.env` holds a bot token and chat id; ship it `0640` and root-owned.
- `venice-say` never prints its token, and reduces exceptions to their type — an HTTP error
  from a bot API can otherwise echo the token-bearing URL.
- No passwords, screen contents or screenshots are stored by the desk. It keeps no state at
  all.

## What the desk still cannot protect you from

Stated plainly, because a security doc that only lists wins is a liability:

- **Screenshots leave the machine.** A look sends an image of whatever is on screen to the
  model endpoint. If a machine belongs to someone else, that is their screen. Choose your
  endpoint accordingly and tell the people whose machines are in the registry.
- **The link grants real control.** A single-use link to a screen-sharing session is a real
  session. Its scoping, TTL and transport are the link sender's responsibility, not the desk's.
- **A human can still be socially engineered.** The desk reduces a hand-off to one sentence and
  one tap. A convincing false sentence is still possible — which is exactly why a reply
  authorizes nothing and the human should see the real screen before acting.
- **Registry entries are trusted.** Anyone who can write `machines.json` can point a name at a
  different host. Treat it as a privileged file.

## The rule that is not technical

> A reply authorizes nothing.

Money movement, escrow release, credentials, logins, billing, legal commitments, irreversible
deletion and first-ever live actions remain the human's own action, every time. The desk makes
reaching the human *fast and visible*. It must never make the crossing *automatic*. If you find
yourself adding a code path where a model's answer causes one of those effects, you have left
the design.
