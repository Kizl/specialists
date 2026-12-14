# Structure

When a new project starts, this agent suggests where its code should go, before the first file is written: which modules hold the
rules, what they need passed in, and what belongs in adapters. The principle is in [`principle.md`](principle.md).

It exists because the [review agents](../review) check code against a structure that is already there. A new project has none, so without
this they have little to check.

## How it works

1. **Is the project new?** Code decides: a git repo with at most 3 code files. Anywhere else it stays silent, because the repo's own structure counts.
2. **Plan.** One small model call decides whether the task builds a program with rules worth separating, and names the modules, adapters and entry
   point for it. Scripts, static pages, prototypes, questions, and tasks that already say how to structure the code get nothing. If the task could mean
   quite different things, it waits for your answer to the coding agent's question.
3. **Check.** Code drops modules named for a technology or a layer (`shared`, `redis`, `services`) and writes the advice.

Measured on 2026-12-13: asked only "I want to build a waiting room", Opus 5.5 asked what kind, got this advice about 6 seconds after
the answer, and put its rules in a module without IO in 3 of 3 sessions. In the one session without this agent, it made no modules.

It speaks at most once per session, and only as advice. It takes 5 to 10 seconds and about $0.001.

## Turn it on

`../../install.sh --agents` prints the config. It needs `"share": ["prompt"]`, because it reads your request. `STRUCTURE_MODEL` changes the
model (default `claude-haiku-5-5`).

## Change it

```bash
python3 -m unittest test_structure    # the checks, no model calls
python3 eval.py --n 3 --show          # every case in evals/cases.jsonl, printing the plans
```
