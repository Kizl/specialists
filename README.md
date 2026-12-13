# Specialists

Narrow advisors for a coding agent, one engineering principle each. They are plugins for other tools. Today that's
[skill-issue](https://github.com/Kizl/skill-issue), which runs them beside the agent and passes on what they find.

There are two kinds:

- **Rules** judge a change from its diff and nothing else. A rule is a markdown file: what to flag, what correct code
  looks like, and what to leave alone. skill-issue makes one small model call per rule on every edit it applies to.
- **Agents** do work a diff can't answer, in several steps and with tools. An agent is a small server.

## Rules

| Specialist | Principle | Flags | Applies to |
|---|---|---|---|
| [`logic-io`](rules/logic-io.md) | Logic is separate from IO | IO inside a module; reading the clock, randomness, ids or environment directly | `**/modules/**` |
| [`module-boundaries`](rules/module-boundaries.md) | Modules don't know about each other | importing from another module, from `adapters/` or `integration/`, or from a shared folder | `**/modules/**` |
| [`unknown-errors`](rules/unknown-errors.md) | Known errors are handled, unknown errors are raised | swallowed errors; unknown values treated as known ones | TS, JS, Python, Go |

All three are advisory: the agent is told, but doesn't have to wait for them.

## Agents

| Specialist | Principle | Does | Speaks |
|---|---|---|---|
| [`prior-art`](agents/prior-art) | Look for prior art before building | finds code, libraries, products and projects that already do what the task is about to build | when a task starts, or when the agent asks |

## Use with skill-issue

With skill-issue installed, link the rules so they apply to every repo you connect:

```bash
./install.sh
```

Edits here then take effect on the next review. Run it again after adding a file.

Agents are off until you add them to skill-issue's config, because they see your prompts. The script prints what to add.

## Change a rule

Most false alarms are prevented by the list of what is *not* a violation. After any change, replay the test
cases from this folder:

```bash
skill-issue eval evals/cases.jsonl --n 3
```

It calls the model for every case, and exits 1 on any miss, false alarm or error. When a rule gets
something wrong in real work, record it with `skill-issue audit label` or `audit miss`, then add it to the
cases with `skill-issue audit export`.

Keep `unknown-errors` advisory. A fix inside a catch body leaves the quoted `catch` line unchanged, so as a
`required` rule it could hold the agent after the problem is fixed.

## Not covered yet

- Modules drawn around business capabilities, and business logic kept out of technical code.
- Parsing outside data at the boundary, and declaring known errors.
- Test tiers, backwards-compatible releases, and the cost of distance, such as a remote call inside a loop.
