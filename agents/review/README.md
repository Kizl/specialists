# Review

Three agents that each check every edit against one engineering principle, with the whole repo in view:
`logic-io`, `module-boundaries` and `unknown-errors`. The principles are the files in [`rules/`](../../rules); this folder only adds
how to check them.

Each is an MCP server with one tool, `review`, started by [skill-issue](https://github.com/Kizl/skill-issue). They need Python 3.9+
and a signed-in `claude` command. There is nothing else to install.

## How they work

**`module-boundaries`** makes no judgement calls. It works out which module the edited file is in, resolves each import the edit added
(relative paths, `tsconfig` aliases, `package.json` imports, workspace packages, Go modules, Python packages) and reports the ones
that leave the module. Modules are the folders inside one called `modules` (or single files in it, if there is an `adapters` or
`integration` folder beside it), or inside a folder the repo's docs say holds independent
parts. One small model call reads the docs to find those, and code checks that the sentence it quotes is there.

**`logic-io`** and **`unknown-errors`** work in three steps:

1. **Read.** One small model call reads the principle and the diff. It reports what the diff shows, and lists the functions that
   decide the rest.
2. **Look up.** If there are any, a read-only agent opens them and follows what they call.
3. **Check.** Code drops any claim whose quoted line isn't one the edit added, or whose proof isn't in the file it names. It also
   drops claims the model is less than 80% sure of.

They skip tests, files that aren't TypeScript, JavaScript, Python or Go, and anything outside a git repo. All of it is advice.

## Turn them on

`../../install.sh --agents` removes the matching rules and prints the config. Don't run an agent and its rule together: the coding
agent would hear everything twice. They see edits and files in the repo, not your prompts.

`REVIEW_MODEL` changes the model (default `claude-haiku-5-5`).

## What to expect

Measured on 2026-12-13:

| | Rules | Agents |
|---|---|---|
| Problems that need more than the diff, or a folder not called `modules` (51 tries) | 25 caught | 46 caught by the first version |
| Real Sonnet 5.5 sessions that ended with the problem still there | 9 of 12 | 1 of 12 |

- On every test case, three runs each, the final version caught 134 of 135 problems, with 1 false alarm in 252 clean reviews. Those
  cases were used to improve it, so expect less on new code. The weakest is a Go call whose returned error is ignored: 16 of 20.
- In the one session that kept its problem, Claude wrote the file with a shell command. skill-issue didn't see those then; in a
  git checkout it does now.
- If you ask for the very thing a principle forbids, Claude usually does what you asked and adds an `allow` comment saying so.
- `module-boundaries` takes well under a second, or about 5 when it has to read the docs. The others take 5 to 20 seconds and about $0.001 an edit.
  Claude keeps working meanwhile, and is woken if it has already finished.
- `unknown-errors` is the one most likely to be arguable. Over every source file of two real repos it made 10 notes. One was a real
  hang and one a real bug in how skill-issue read replies; some of the rest are a matter of taste.

## Change them

```bash
python3 -m unittest test_review                        # the checks, no model calls
python3 eval.py --n 3 --also ../../evals/cases.jsonl   # every case, against the small repos in evals/repos
```
