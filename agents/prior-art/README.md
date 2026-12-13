# Prior art

When a task starts, this agent looks for what already exists, in the repo and in the package registry, and tells
the coding agent before it builds its own.

It is an MCP server with one tool, `review`, started by [skill-issue](https://github.com/Kizl/skill-issue). It needs
Python 3.9+ and a signed-in `claude` command. There is nothing else to install.

## How it works

1. **Triage.** One small model call decides whether the task builds something worth researching. Fixes, renames, config,
   tests and questions stop here.
2. **Search.** A read-only agent looks through the repo for code that already does it. It can read, grep and glob inside
   the project, and nothing else. It can't read `.env*`, `*.pem` or `*.key` files, and the project's own hooks and
   instructions aren't loaded.
3. **Check.** Code, not the model, decides what is passed on. The quoted line must be in the file it names. A library must
   be in its registry (npm, PyPI or Go) and, on npm, not deprecated. Anything the agent started using in the meantime is dropped.

It also answers when the coding agent uses `consult` or `share_context`. All of it is advice; it never blocks.

## Turn it on

Add this to `~/.skill-issue/config.json` for every repo, or to a repo's `.skill-issue/config.json` for one
(`../../install.sh` prints it with the path filled in):

```json
{"advisors": {"prior-art": {
  "command": "python3", "args": ["/path/to/specialists/agents/prior-art/prior_art.py"],
  "share": ["prompt", "context"]}}}
```

`share` is your consent for it to see your prompts. They go to Claude through your own login, as they already do. Only the
name of a suggested library is sent to a package registry.

To run one copy for every session, start `python3 prior_art.py --http 127.0.0.1:7610` and use
`"url": "http://127.0.0.1:7610/mcp"` in place of `command` and `args`.

`PRIOR_ART_MODEL` changes the model (default `claude-haiku-5-5`).

## What to expect

Measured on 2026-12-13:

- It takes about 15 seconds and $0.001 per task, or 3 seconds when there is nothing to say. The coding agent keeps
  working meanwhile, so advice lands on one of its next steps, sometimes after it has begun writing.
- On the test cases, three runs each, it made 30 of 30 expected finds and stayed silent on 24 of 24 routine tasks.
- In 36 real Sonnet 5.5 sessions on six harder tasks, the agent reused what existed in 12 of 18 runs with it and 9 of 18
  without. That is a small sample. Sonnet finds most things by itself; the gain came from one helper it otherwise missed
  and one library. When it declined a suggested library, it said why.

## Change it

```bash
python3 -m unittest test_prior_art   # the checks and the workflow, no model calls
python3 eval.py --n 3                # every case in evals/cases.jsonl, against the small shop in evals/fixture
```

`eval.py` exits 1 on a missed find, on noise or on an error. Finds beyond the expected ones are printed as `EXTRA`, to judge
by eye. To test against your own repo, write cases for it and pass `--cases FILE --repo DIR`.

`skill_issue_advisor.py` is a copy of skill-issue's Python SDK (Apache-2.0), because it isn't on PyPI yet.
