# Prior art

When a task starts, this agent looks for what already exists, in the repo and in the world, and tells the coding agent.
Nobody has to ask for it: "build a waiting room service" is enough.

It is an MCP server with one tool, `review`, started by [twocents](https://github.com/Kizl/twocents). It needs
Python 3.9+ and a signed-in `claude` command. There is nothing else to install.

## How it works

1. **Triage.** One small model call decides whether the task builds something worth researching. Fixes, renames, config,
   tests and questions stop here. If the words could mean quite different products ("a waiting room"), it waits: for your answer when
   the coding agent asks what you mean, for your next message, or else for the first file it writes.
2. **Search.** A read-only agent looks through the repo for code that already does it. It can read, grep and glob inside
   the project, and nothing else. It can't read `.env*`, `*.pem` or `*.key` files, and the project's own hooks and
   instructions aren't loaded.
   If the task is to build or design a whole system of a kind others have built, a second agent searches the web for products,
   open source projects and libraries. That happens once per session for each question.
3. **Check.** Code, not the model, decides what is passed on. The quoted line must be in the file it names. A library must
   be in its registry (npm, PyPI or Go) and, on npm, not deprecated. A link
   must open, and a GitHub project's stars, last push and archived state come from GitHub. Projects with under 100 stars are
   marked unproven, and at most one is passed on. Anything the agent started using in the meantime is dropped.

Triage runs while twocents holds the start of the task (3 seconds by default). When it finds a task worth researching, prior-art
tells the coding agent straight away, in one of two ways (`--start` in its `args`):

- **`wait`** (default): "I'm looking for existing code, libraries and products for this. Call `wait_for_advice` before you start
  building." Search and check run in the background, and what they find comes back when the agent waits. If it doesn't wait, the notes
  reach it with a later step, or with your next message once it has finished; it isn't woken for them. It asks the agent to wait only
  when it's checking a library or searching the web, where what exists could change what gets built. A search of the repo alone sends
  what it finds when it's found, with nothing said up front: it often turns up only code the agent wrote itself, which it leaves out.
- **`consider`**: "Before you build this, look for what already exists", naming what to look for. Nothing is researched: it's instant,
  and costs only the triage call.

Within a session it doesn't suggest the same thing twice, or point the agent to code the agent wrote itself. Triage knows what
the session has already researched, so an answer or a decision about that work ("build it in the app") isn't researched again. A question the agent
asks with `consult` is answered in full before it goes on. With twocents 0.5.0, which has no `wait_for_advice`, it researches in the
background without asking the agent to wait.

Outside a git repo it never looks at files, so a session started in your home folder isn't searched.

It also answers when the coding agent uses `consult` or `share_context`. All of it is advice; it never blocks.

## Turn it on

Add this to `~/.twocents/config.json` for every repo, or to a repo's `.twocents/config.json` for one
(`../../install.sh` prints it with the path filled in). In a repo's config, run `twocents trust` afterwards:
twocents won't start an advisor from a repo until you approve it.

```json
{"advisors": {"prior-art": {
  "command": "python3", "args": ["/path/to/specialists/agents/prior-art/prior_art.py"],
  "share": ["prompt", "context"]}}}
```

`share` is your consent for it to see your prompts. They go to Claude through your own login, as they already do. Two
things go further: the name of a suggested library goes to its package registry, and a generic question goes to a web search. The
question is written by a model told to leave out names and anything confidential; it is in the log as `question`. Nothing checks
that, so turn this agent off in repos where even the kind of system you are building is secret.

To run one copy for every session, start `python3 prior_art.py --http 127.0.0.1:7610` and use
`"url": "http://127.0.0.1:7610/mcp"` in place of `command` and `args`.

`PRIOR_ART_MODEL` changes the model (default `claude-haiku-5-5`), and `PRIOR_ART_WEB_MODEL` the one for web research.

## What to expect

Measured on 2026-12-13:

- It takes about 15 seconds and $0.001 per task, or 3 seconds when there is nothing to say. The coding agent keeps
  working meanwhile, so advice lands on one of its next steps, sometimes after it has begun writing.
- Web research takes 35 to 60 seconds and about $0.20 to $0.30. Claude has often finished a short design by then. The results
  then come with your next message, before it builds anything.
- Asked only to "kick off development of a waiting room service", with no mention of prior art, Sonnet 5.5 weighed buying or
  adopting in 3 of 3 runs with it and 0 of 3 without.
- On the repo test cases, three runs each, it made 30 of 30 expected finds and stayed silent on 24 of 24 routine tasks.
- In 36 real Sonnet 5.5 sessions on six harder tasks in existing repos, the agent reused what existed in 12 of 18 runs with it and 9 of 18
  without. That is a small sample. Sonnet finds most things by itself; the gain came from one helper it otherwise missed
  and one library. When it declined a suggested library, it said why.

## Change it

```bash
python3 -m unittest test_prior_art   # the checks and the workflow, no model calls
python3 eval.py --n 3                # every case in evals/cases.jsonl, against the small shop in evals/fixture
```

`eval.py` exits 1 on a missed find, on noise or on an error. Finds beyond the expected ones are printed as `EXTRA`, to judge
by eye. To test against your own repo, write cases for it and pass `--cases FILE --repo DIR`.

`../twocents_advisor.py` is a copy of twocents's Python SDK (Apache-2.0), because it isn't on PyPI yet.
