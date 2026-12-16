#!/usr/bin/env python3
"""Replay edits against the agents. logic-io and unknown-errors call the model for every case.

  python3 eval.py [--n 3] [--only io-helper,alias] [--principle logic-io] [--also ../../evals/cases.jsonl]

Each case makes one edit in a copy of a small repo from evals/repos. `flag` lists the lines that must be reported; anything
else is a false alarm. `history` lists advice the coding agent declined earlier in the session. `files` is what else has changed by then, such as the file code was moved out of. `mention`: it must note, as context, that moved code
already had a problem; otherwise it mustn't. `because` is the other file the message must point to. Exits 1 on a miss, a false alarm or an error. --also replays rule cases, which have a diff and no repo.
"""
import argparse
import collections
import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit import Memory  # noqa: E402
from review import clean, plan_review, review_change  # noqa: E402
from twocents_advisor import AddedLine, Outcome  # noqa: E402

HERE = Path(__file__).parent


def setup(case, tmp):
    """The repo after the edit, its diff and the added lines."""
    d = Path(tempfile.mkdtemp(dir=tmp))
    if "repo" in case:
        shutil.copytree(HERE / "evals/repos" / case["repo"], d, dirs_exist_ok=True)

    def git(*a):
        return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True, text=True).stdout
    git("init", "-q"), git("add", "-A"), git("commit", "-qm", "x", "--allow-empty")
    for name, text in (case.get("files") or {}).items():  # what else has changed by then, such as the file code was moved out of
        (d / name).write_text(text)
    f = d / case["file"]
    f.parent.mkdir(parents=True, exist_ok=True)
    if "content" in case:
        f.write_text(case["content"])
        git("add", "-AN")
        diff = git("diff", "--", case["file"])
        diff = diff[diff.index("--- "):].replace("--- /dev/null", f"--- a/{case['file']}")
    else:  # a whole new file, given as a diff
        diff = case["diff"]
        f.write_text("".join(l[1:] + "\n" for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++")))
    added, n = [], 0
    for l in diff.splitlines():
        if l.startswith("@@"):
            n = int(l.split("+")[1].split(",")[0].split()[0]) - 1
        elif l.startswith("+") and not l.startswith("+++"):
            n += 1
            added.append(AddedLine(n, l[1:]))
        elif not l.startswith("-"):
            n += 1
    return str(d), diff, added


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--only")
    ap.add_argument("--principle")
    ap.add_argument("--also")
    ap.add_argument("--parallel", type=int, default=8)
    ap.add_argument("--plans", action="store_true", help="replay the plans in evals/plans.jsonl instead: what a coding agent says it will do")
    a = ap.parse_args()
    if a.plans:
        return plans(a)
    cases = [json.loads(l) for f in [HERE / "evals/cases.jsonl"] + ([a.also] if a.also else []) for l in open(f) if l.strip()]
    for c in cases:
        c.setdefault("principle", c.get("rule"))
    cases = [c for c in cases if (not a.only or c["id"] in a.only.split(",")) and a.principle in (None, c["principle"])]
    tmp = tempfile.mkdtemp()

    def one(c):
        t = time.time()
        try:
            root, diff, added = setup(c, tmp)
            memory = Memory(root)
            for h in c.get("history") or []:
                memory.heard(Outcome(finding="", rule=h["rule"], text=h.get("text", ""), result=h.get("result", "declined"),
                                     evidence=h["evidence"], reason=h.get("reason", "")), h.get("file", ""))
            return c, review_change(c["principle"], root, c["file"], diff, added, session=root, memory=memory), time.time() - t, None
        except Exception as e:
            return c, [], time.time() - t, e

    err = io.StringIO()
    with contextlib.redirect_stderr(err), ThreadPoolExecutor(a.parallel) as ex:
        results = list(ex.map(one, [c for c in cases for _ in range(a.n)]))
    tally = collections.defaultdict(collections.Counter)
    for c, found, secs, e in results:
        t = tally[c["principle"]]
        t["runs"] += 1
        t["secs"] += secs
        if e:
            t["errors"] += 1
            print(f"ERROR        {c['id']}: {e}")
            continue
        mentioned = [f for f in found if f.get("kind") == "context"]
        found = [f for f in found if f.get("kind") != "context"]
        if mentioned and not c.get("mention") or c.get("mention") and not mentioned:
            t["mention"] += 1
            print(f"MENTION      {c['id']}: {'said' if mentioned else 'should have said'} that the code already had a problem")
        said = {clean(f["evidence"]): f for f in found}
        expected = set()
        for want in c.get("flag") or []:  # a list means any of these lines will do
            lines = {clean(w) for w in (want if isinstance(want, list) else [want])}
            expected |= lines
            t["want"] += 1
            t["got"] += bool(lines & set(said))
            if not lines & set(said):
                print(f"MISSED       {c['id']}: {want}")
        if c.get("because") and said and not any(c["because"] in f["message"] for f in said.values()):
            t["got"] -= 1
            print(f"VAGUE        {c['id']}: doesn't point to {c['because']}")
        extra = [f for line, f in said.items() if line not in expected]
        t["clean"] += not c.get("flag")
        t["noisy"] += bool(extra)
        for f in extra:
            print(f"FALSE ALARM  {c['id']}: {f['evidence'].strip()}\n             {f['message']}")
    cost = collections.Counter()
    for l in err.getvalue().splitlines():
        d = json.loads(l) if l.startswith("{") else {}
        cost[d.get("review", "layout")] += d.get("cost", 0)
    print()
    for p, t in sorted(tally.items()):
        print(f"{p:18} caught {t['got']}/{t['want']}   false alarms {t['noisy']}/{t['runs']} reviews   errors {t['errors']}"
              f"   avg {t['secs'] / t['runs']:.1f}s   ${cost[p] / t['runs']:.4f} per review")
    shutil.rmtree(tmp)
    sys.exit(any(t["got"] < t["want"] or t["noisy"] or t["errors"] or t["mention"] for t in tally.values()))


def plans(a):
    """Each plan must get a note for `flag` (a rule id, or * for any), and nothing else; a plan without `flag` must get nothing."""
    cases = [json.loads(l) for l in open(HERE / "evals/plans.jsonl") if l.strip()]
    cases = [c for c in cases if (not a.only or c["id"] in a.only.split(",")) and a.principle in (None, c["principle"])]
    tmp = tempfile.mkdtemp()

    def one(c):
        d = Path(tempfile.mkdtemp(dir=tmp))
        shutil.copytree(HERE / "evals/repos" / c["repo"], d, dirs_exist_ok=True)
        subprocess.run(["git", "init", "-q", d], check=True)
        try:
            return c, plan_review(c["principle"], str(d), c["plan"]), None
        except Exception as e:
            return c, [], e

    err = io.StringIO()
    with contextlib.redirect_stderr(err), ThreadPoolExecutor(a.parallel) as ex:
        results = list(ex.map(one, [c for c in cases for _ in range(a.n)]))
    t = collections.Counter()
    for c, found, e in results:
        if e:
            t["errors"] += 1
            print(f"ERROR        {c['id']}: {e}")
            continue
        rules = [f["rule"].removeprefix("plan/") for f in found]
        if c.get("flag"):
            t["want"] += 1
            hit = c["flag"] == "*" and rules or c["flag"] in rules
            t["got"] += bool(hit)
            if not hit:
                print(f"MISSED       {c['id']}")
        extra = [f for f in found if c.get("flag") not in ("*", f["rule"].removeprefix("plan/"))]
        t["noisy"] += bool(extra)
        for f in extra:
            print(f"FALSE ALARM  {c['id']}: {f['message']}")
    cost = sum(json.loads(l).get("cost", 0) for l in err.getvalue().splitlines() if l.startswith("{"))
    print(f"\nplans  caught {t['got']}/{t['want']}   false alarms {t['noisy']}/{len(results)} plans   errors {t['errors']}   ${cost / max(len(results), 1):.4f} per plan")
    shutil.rmtree(tmp)
    sys.exit(bool(t["got"] < t["want"] or t["noisy"] or t["errors"]))


if __name__ == "__main__":
    main()
