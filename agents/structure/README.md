# Structure

When a new project starts, this agent suggests where its code should go, before the first file is written: which modules hold the
rules, what they need passed in, and what belongs in adapters. The principle is in [`principle.md`](principle.md).

When you ask to reorganise existing code, it reads that code and suggests a split: the parts, a safe order, and the lines that are easy to lose.

It exists because the [review agents](../review) check code against a structure that is already there. A new project has none, so without
this they have little to check.

## In a new project

1. **Is the project new?** Code decides: a git repo with at most 3 code files. In a repo with more, see below.
2. **Plan.** One small model call decides whether the task builds a program with rules worth separating, and names the modules, adapters and entry
   point for it. Scripts, static pages, prototypes, questions, and tasks that already say how to structure the code get nothing. If the task could mean
   quite different things, it waits for your answer to the coding agent's question.
3. **Check.** Code drops modules named for a technology or a layer (`shared`, `redis`, `services`) and writes the advice.

Measured on 2026-12-13: asked only "I want to build a waiting room", Opus 5.5 asked what kind, got this advice about 6 seconds after
the answer, and put its rules in a module without IO in 3 of 3 sessions. In the one session without this agent, it made no modules.

This takes 5 to 10 seconds and about $0.001.

## In a repo with code

The repo's own structure counts, so it stays silent unless the task is to reorganise something.

1. **Is this a reorganisation?** Code looks for words like "split" and "refactor". If there are any, one small model call decides, and names the files. Features, fixes and
   renames get nothing. Neither does a task that already says where the code should go.
2. **Read.** A read-only agent reads those files and proposes a split that follows the repo's own layout and leaves the behaviour alone.
3. **Check.** Code drops any "easy to lose" line that isn't in the file it names. The reasons given beside them are the model's, and aren't checked.

This takes about 30 seconds for a 1,000-line file, and under a cent. Claude has usually started by then, so it arrives as a second opinion.

Don't expect much from this part yet. On 2026-12-14, Opus 5.5 split twocents's 1,054-line `engine.go` three times with the advice. All three kept the tests passing, but so did
the one session without any advisors, and the session that followed the advice most closely moved the least code (it left 803 lines; the others left 264 and 284, and the one without advisors 517).

It gives one plan per session, and only as advice. After that it keeps watching, in code and with no model calls:

- **After a layout for a new project:** the first code file written outside `modules/` and `adapters/` that isn't an entry point, a test or a config file
  gets one note saying where the layout put things.
- **During a reorganisation:** when a line it marked as easy to lose is gone from the whole repo, it says so once. A line that only moved is still in the repo, so it says nothing.

## Turn it on

`../../install.sh --agents` prints the config. It needs `"share": ["prompt"]`, because it reads your request. `STRUCTURE_MODEL` changes the
model (default `claude-haiku-5-5`).

## Change it

```bash
python3 -m unittest test_structure    # the checks, no model calls
python3 eval.py --n 3 --show          # every case in evals/cases.jsonl, printing the plans
```
