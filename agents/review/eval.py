#!/usr/bin/env python3
"""Replay edits against the agents. logic-io and unknown-errors call the model for every case.

  python3 eval.py [--n 3] [--only io-helper,alias] [--principle logic-io] [--also ../../evals/cases.jsonl]

Each case makes one edit in a copy of a small repo from evals/repos. `flag` lists the lines that must be reported; anything
else is a false alarm. `because` is the other file the message must point to. Exits 1 on a miss, a false alarm or an error. --also replays rule cases, which have a diff and no repo.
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
from review import clean, review_change  # noqa: E402
from skill_issue_advisor import AddedLine  # noqa: E402

HERE = Path(__file__).parent


def setup(case, tmp):
    """The repo after the edit, its diff and the added lines."""
    d = Path(tempfile.mkdtemp(dir=tmp))
    if "repo" in case:
        shutil.copytree(HERE / "evals/repos" / case["repo"], d, dirs_exist_ok=True)

    def git(*a):
        return subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True, text=True).stdout
    git("init", "-q"), git("add", "-A"), git("commit", "-qm", "x", "--allow-empty")
    f = d / case["file"]
    f.parent.mkdir(parents=True, exist_ok=True)
    if "content" in case:
        f.write_text(case["content"])
        git("add", "-AN")
        diff = git("diff")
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
    a = ap.parse_args()
    cases = [json.loads(l) for f in [HERE / "evals/cases.jsonl"] + ([a.also] if a.also else []) for l in open(f) if l.strip()]
    for c in cases:
        c.setdefault("principle", c.get("rule"))
    cases = [c for c in cases if (not a.only or c["id"] in a.only.split(",")) and a.principle in (None, c["principle"])]
    tmp = tempfile.mkdtemp()

    def one(c):
        t = time.time()
        try:
            root, diff, added = setup(c, tmp)
            return c, review_change(c["principle"], root, c["file"], diff, added), time.time() - t, None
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
        said = {clean(f["evidence"]): f for f in found if f["confidence"] >= 0.7}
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
    sys.exit(any(t["got"] < t["want"] or t["noisy"] or t["errors"] for t in tally.values()))


if __name__ == "__main__":
    main()
