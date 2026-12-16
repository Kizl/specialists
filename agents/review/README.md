# Review

Three agents that each check every edit against one engineering principle, with the whole repo in view:
`logic-io`, `module-boundaries` and `unknown-errors`. The principles are the files in [`rules/`](../../rules); this folder only adds
how to check them.

Each is an MCP server with one tool, `review`, started by [twocents](https://github.com/Kizl/twocents). They need Python 3.9+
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

**They remember the session.** When Claude declines one of their findings, twocents tells them, and later reviews take it into account:
the same rule on the same line is never raised again, and the reason goes into later reviews so they don't repeat advice that it covers.
They see Claude's reason only if you share `"context"` with them, as the config `install.sh` prints does for `logic-io` and `unknown-errors`. Otherwise
they know only that it was declined, and skip only the exact same finding. `module-boundaries` calls no model, so it has no use for the reason.

**They check plans, before the code.** When Claude says what it is about to do with `share_context`, each agent checks the plan
against its principle with one small model call, and sends a note if the plan as written would break it, quoting the words that say
so. Code drops a note whose quote isn't in the plan. The plan reaches them only if you share `"context"` with them. Claude shares a plan
when it chooses to, which is not every time.

**They review a burst of edits together.** When Claude edits a file again before the review of its last edit has finished, the new
review covers everything changed since that burst began, and the older review's findings are dropped, so a half-finished edit isn't judged
on its own. A single edit is reviewed as it was sent. Nothing waits: twocents runs only a few advisor calls at once.

**They follow up.** A problem already raised in the session isn't raised again. If a fix only replaced the line with one that does the same
thing, the new finding says so. When Claude declines a finding, they work out which function it was about, and drop later findings of the same
rule about that function, wherever they come up: a line that calls it or passes it on, or another line in it.

## What counts as its business

The agents judge what an edit did to the code, not the code it was done to. `origin.py` works out which added lines were already in the
repo, in this file or another, and what changed on the way. It uses git and what it saw earlier in the session, so it doesn't matter
whether the code was pasted or cut first. Each agent then has its own policy:

| | New code | Code that only moved | Strictness |
|---|---|---|---|
| `module-boundaries` | reported | A moved import is a new dependency, and is reported, unless the old file was in the same module and already had it | Required: Claude has to deal with it before it stops. Advice if the modules were worked out from your docs |
| `logic-io` | reported | Judged by where it is now: IO that moved into a module is reported, IO that was already in one isn't | Advice |
| `unknown-errors` | reported | Old problems aren't reported. Error handling that got lost on the way is | Advice |

While the original is still there, an agent can't tell a move from a copy. An old problem then gets one note per file it came from: if this is a
move, leave it as it is; if it's a copy, don't copy the problem.

Add `"--scope", "touched"` to an agent's `args` to hear, once per file, about old problems in code that moved. It has no effect on `module-boundaries`.

They skip tests, files that aren't TypeScript, JavaScript, Python or Go, and anything outside a git repo. They never change files.

## Turn them on

`../../install.sh --agents` removes the matching rules and prints the config. Don't run an agent and its rule together: the coding
agent would hear everything twice. They see edits and files in the repo, not your prompts. In that config, `logic-io` and `unknown-errors` also get what the coding agent shares with `share_context` (its plans) and its reason when it declines their advice. Add `"share": ["context"]` to `module-boundaries` for it to check plans too.

`REVIEW_MODEL` changes the model (default `claude-haiku-5-5`).

## What to expect

Measured on 2026-12-13:

| | Rules | Agents |
|---|---|---|
| Problems that need more than the diff, or a folder not called `modules` (51 tries) | 25 caught | 46 caught by the first version |
| Real Sonnet 5.5 sessions that ended with the problem still there | 9 of 12 | 1 of 12 |

- On every test case, three runs each, the final version caught 134 of 135 problems, with 1 false alarm in 252 clean reviews. Those
  cases were used to improve it, so expect less on new code. The weakest is a Go call whose returned error is ignored: 16 of 20.
- In the one session that kept its problem, Claude wrote the file with a shell command. twocents didn't see those then; in a
  git checkout it does now.
- In refactors, measured on 2026-12-14: the 23 test cases for moved code had a false alarm in 21 of 46 reviews before the agents knew what had moved, and in none
  of 69 since, with no real problem missed. These cases were also used to improve it.
- As a harder test, 18 error checks were deleted, one at a time, from files that Claude had split out of twocents's 1,054-line `engine.go`. The agent noticed
  14 or 15 of them in each of three runs, and said nothing about the 28 files as Claude wrote them.
- Code that is deleted and doesn't turn up anywhere isn't noticed: the agents look at one edit at a time.
- If you ask for the very thing a principle forbids, Claude usually does what you asked and says so. (Measured when it said so in a code comment; now it is meant to use `decline`, which these runs predate.)
- `module-boundaries` takes well under a second, or about 5 when it has to read the docs. The others take 5 to 20 seconds and about $0.001 an edit.
  Claude keeps working meanwhile, and is woken if it has already finished.
- `unknown-errors` is the one most likely to be arguable. Over every source file of two real repos it made 10 notes. One was a real
  hang and one a real bug in how twocents read replies; some of the rest are a matter of taste.

## Change them

```bash
python3 -m unittest test_review test_origin            # the checks, no model calls
python3 eval.py --n 3 --also ../../evals/cases.jsonl   # every case, against the small repos in evals/repos
```
