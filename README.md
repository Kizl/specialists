# Specialists

Narrow advisors for a coding agent, one engineering principle each. They are plugins for other tools. Today that's
[twocents](https://github.com/Kizl/twocents), which runs them beside the agent and passes on what they find.

There are two kinds:

- **Rules** judge a change from its diff and nothing else. A rule is a markdown file: what to flag, what correct code
  looks like, and what to leave alone. twocents makes one small model call per rule on every edit it applies to.
- **Agents** do work a diff can't answer, in several steps and with tools. An agent is a small server.

## Rules

| Specialist | Principle | Flags | Applies to |
|---|---|---|---|
| [`logic-io`](rules/logic-io.md) | Logic is separate from IO | IO inside a module; reading the clock, randomness, ids or environment directly | `**/modules/**` |
| [`module-boundaries`](rules/module-boundaries.md) | Modules don't know about each other | importing from another module, from `adapters/` or `integration/`, or from a shared folder | `**/modules/**` |
| [`unknown-errors`](rules/unknown-errors.md) | Known errors are handled, unknown errors are raised | swallowed errors; unknown values treated as known ones | TS, JS, Python, Go |

All three are advisory: the agent is told, but doesn't have to wait for them.

Each also has an agent, below, that judges by the same text with the rest of the repo in view. Use one or the other: with both
on, the coding agent hears everything twice.

## Agents

| Specialist | Principle | Does | Speaks |
|---|---|---|---|
| [`prior-art`](agents/prior-art) | Look for prior art before building | finds code, libraries, products and projects that already do what the task is about to build | when a task starts, or when the agent asks |
| [`structure`](agents/structure) | Logic is separate from IO; modules don't know about each other | suggests where code should go, in a new project or when existing code is reorganised | when such a task starts |
| [`logic-io`](agents/review) | Logic is separate from IO | follows the functions an edit calls, to see whether they do IO | after an edit inside a module |
| [`module-boundaries`](agents/review) | Modules don't know about each other | resolves every import an edit adds, and finds modules that aren't in a folder called `modules` | after an edit inside a module |
| [`unknown-errors`](agents/review) | Known errors are handled, unknown errors are raised | checks whether the functions an edit calls hide or return failures it ignores | after an edit to code |

**In existing code, agents judge the change and not what was there before.** Code that only moved isn't new code, and [each reviewer](agents/review#what-counts-as-its-business)
has its own policy for it. The rules can't tell the difference: they see only the diff.

**Agents only advise.** They send messages to the coding agent, which decides what to do and is the only one that changes files. They
read and search, and nothing else: `agents/kit.py` refuses to give a model a tool that can edit files or run commands.

**Agents remember the session.** `kit.Agent` keeps what each agent knows about a session, including what came of its advice: twocents
tells it when the coding agent fixes, declines or ignores a finding. An agent can also keep working after it replies, and speak when it's
ready. That advice reaches the coding agent with its next step or turn, so the reviewers still reply within the review.

**The coding agent can answer them.** With twocents 0.7.0 or later, the coding agent can `reply` to any finding or note, and only the agent that
sent it hears. The agent answers back with one model call: it answers the question, or says why its advice still stands. When the reply shows
the advice was wrong or doesn't fit, for example a deliberate choice it misread, it withdraws it for the rest of that session. A withdrawal
counts as a decline, so the agent doesn't raise it again. Replies need no `"context"` setting: each is the coding agent's own short answer,
written for the one agent whose advice it answers.

**They keep track of sessions.** With twocents 0.8.0 or later, the agents hear when a coding session starts, resumes, is compacted
or ends. A session the user clears starts with an empty memory. A resumed one keeps what was turned down and why. When memory runs
short, sessions that ended are dropped first. `kit.Agent` does this by default, and `on_session` lets an agent do more, such as repeat
the one point that matters after the coding agent's history is compacted.

## What leaves your machine

The agents call models through [Claude Code](https://claude.com/claude-code), with your login and at your cost: mostly `claude-haiku-5-5`, at about $0.001 a call. `prior-art`
also searches the web, which costs far more (about $0.20 to $0.30 a search), and looks up packages and links it finds.

| Agent | Reads |
|---|---|
| `prior-art` | your requests, your answers, what the coding agent shares or asks, and your repo's code. A web search gets a question it writes from these, not your code |
| `structure` | your requests and answers, and the names of your files. When you ask to reorganise code, also that code |
| `logic-io`, `unknown-errors` | each edit, and the code it calls. With the suggested config (`"share": ["context"]`), also the coding agent's reason when it declines their advice. Without it, they only learn that it was declined |
| `module-boundaries` | each edit, and the imports it adds. It rarely needs a model: it reads your docs with one if the repo has no `modules` folder. It's told when its advice is declined, but not why |

Each agent also reads the coding agent's replies to its own advice, which the coding agent writes for that agent alone.

None of them read `.env` files, `*.pem` or `*.key`.

## Use with twocents

You need macOS or Linux, Python 3.9 or later, git, Claude Code, signed in, and twocents 0.8.0 or later
(`go install github.com/Kizl/twocents/cmd/twocents@v0.8.0`). Under an older twocents the agents still work, with less: under 0.7.0,
they don't hear when sessions start, resume, are compacted or end; under 0.6.0,
the coding agent can't reply to them; under 0.5.0,
`prior-art` can't ask the coding agent to wait and twocents doesn't ask for plans; before 0.5.0, `prior-art` answers only once its
research is done, and the reviewers don't hear what came of their advice.

With twocents installed, link the rules so they apply to every repo you connect:

```bash
./install.sh
```

Edits here then take effect on the next review. Run it again after adding a file.

To use the agents in place of the rules:

```bash
./install.sh --agents
```

That removes the rule links and prints what to add to twocents's config. Agents are off until you add it.

## Change a rule

The rule files are the only copy of each principle, so a change here also changes the agent. Test the agents with
`python3 agents/review/eval.py --n 3 --also evals/cases.jsonl`.

Most false alarms are prevented by the list of what is *not* a violation. After any change, replay the test
cases from this folder:

```bash
twocents eval evals/cases.jsonl --n 3
```

It calls the model for every case, and exits 1 on any miss, false alarm or error. When a rule gets
something wrong in real work, record it with `twocents audit label` or `audit miss`, then add it to the
cases with `twocents audit export`.

To see why an agent kept quiet on real work, turn on `"debug": true` in its entry in `~/.twocents/config.json`
(a twocents newer than 0.8.0), then run `twocents audit edits --debug`. Each agent says whether it skipped the edit and
why (not code, not a git repo, outside any module) or what it checked: the imports it looked at, what the model
found, and what it dropped as too unsure. In an agent, `kit.why("...")` adds a reason, and everything `kit.log`
records during a review is included. None of it reaches the coding agent. Turn it off when you're done.

Keep `unknown-errors` advisory. A fix inside a catch body leaves the quoted `catch` line unchanged, so as a
`required` rule it could hold the agent after the problem is fixed.

## Try them in whole sessions

Evals check one advisor on one input. [`trials/`](trials) runs whole Claude Code sessions with advisors on and reports what happened: whether
Claude shared its plan and waited when asked, what each advisor said and what came of it, and the cost.

```bash
python3 trials/run.py trials/scenarios/library.json --n 3
```

## Not covered yet

- Modules drawn around business capabilities, and business logic kept out of technical code.
- Parsing outside data at the boundary, and declaring known errors.
- Test tiers, backwards-compatible releases, and the cost of distance, such as a remote call inside a loop.

## License

[Apache-2.0](LICENSE).
