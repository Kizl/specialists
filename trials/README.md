# Trials

Evals check one advisor on one input. A trial runs whole Claude Code sessions with advisors on, and reports what happened: whether Claude
shared its plan before writing code, whether it waited when asked, what each advisor said, what came of it, and what it all cost.

```bash
python3 trials/run.py trials/scenarios/library.json            # one run
python3 trials/run.py trials/scenarios/library.json --n 3      # three, two at a time
python3 trials/run.py --report trials/out/library-20261216-1712  # print a finished trial's report again
```

Each run gets a fresh copy of the scenario's repo, its own twocents home (so it never touches yours), and the advisors exactly as
`install.sh` prints them. It sends the scenario's messages to `claude -p`, one turn at a time, and reads what happened from Claude's own
output, the twocents audit and the twocents log. Everything is kept in `trials/out/`, which git ignores: each run's repo, Claude's output
for each turn, the audit, and `summary.json`.

It spends real money. A turn that builds something costs Claude $0.40 to $1.30. Advisors cost far less, except prior-art's web search
(about $0.25 each).

## Scenarios

| | Repo | Advisors | What it shows |
|---|---|---|---|
| `library.json` | empty | all five | a new project: structure's layout, prior-art's research and wait, plans, reviews |
| `billing.json` | review's `shop` | the three review agents | plans and edits in a repo with modules, where the task invites IO and the clock into a module |
| `rate-limit.json` | prior-art's fixture | prior-art | adopt or build: a library for one turn, hosted products for the next |

A scenario is JSON: `repo` (copied into the run; leave it out for an empty project), `advisors` (names from `install.sh`), `share` (consent
beyond `install.sh`'s, per advisor), `turns` (what the user says, in order), `tools` (allowed besides edits and twocents's own tools), and
`twocents` (config to merge in, such as `{"wait_for_advice_seconds": 60}`).

## What the report counts

- **plan shared:** of the turns that edited code, how many called `share_context`, and how many did so before the first edit.
- **asked to wait:** turns where prior-art said it was researching; whether Claude called `wait_for_advice`; and whether anything came of
  the research.
- **issues and outcomes:** what each advisor raised, and whether it was fixed, declined or ignored. Whether an issue was right is for you to
  judge: each one is listed.
- **cost:** Claude's per run, and each advisor's, from what it logged. An advisor that doesn't log its cost shows nothing.
- **bursts:** how often an edit came while the file's last review was still running, and was reviewed together with it. Each review
  agent counts its own, so one burst seen by three of them counts three times.

`--twocents` runs another twocents binary, such as one built from a branch, to compare.

## Comparing delivery: skills + memory against twocents

`compare.py` runs the same tasks in up to three arms and scores the code each one ends with:

```bash
python3 trials/compare.py trials/compare/billing.json trials/compare/webhook.json            # every arm, once each
python3 trials/compare.py trials/compare/*.json --arms skills,twocents --n 3
python3 trials/compare.py --report trials/out/compare-20261219-1043                          # the report again
```

- **baseline**: plain Claude Code.
- **skills**: each of the task's rules becomes a project skill made from `rules/<rule>.md`, and `CLAUDE.md` (Claude Code's project
  memory) says they exist and when to read them.
- **twocents**: the same rules as review advisors, set up as `run.py` does.

Every arm runs with only project settings and only the MCP servers it is given, so your own hooks, skills, memory and twocents server stay
out. A task in `trials/compare/` is a scenario with `rules` instead of `advisors`, and `traps`: the mistakes it invites. The score reads
what the final code adds under `src/`, so a mistake that was made and then fixed doesn't count; checks that can only be heuristic are
listed under "check by hand". Read the diffs too: with one or two runs a task, the score is a pointer, not a result.
