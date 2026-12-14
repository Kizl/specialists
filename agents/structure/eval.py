#!/usr/bin/env python3
"""Replay tasks against the agent, in an empty repo or a copy of one of ../review/evals/repos. Calls the model for every case.

  python3 eval.py [--n 3] [--only lobby,script] [--show]

A case says what it should do: `plan`, stay `silent`, `wait` for the user to say what is meant, or be `quiet` (either of those). `not` lists words a plan
must not contain, `has` those it must. Exits 1 on anything else.
"""
import argparse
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
from structure import plan  # noqa: E402

HERE = Path(__file__).parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--only")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    cases = [json.loads(l) for l in open(HERE / "evals/cases.jsonl") if l.strip()]
    cases = [c for c in cases if not a.only or c["id"] in a.only.split(",")]
    tmp = tempfile.mkdtemp()

    def one(c):
        repo = tempfile.mkdtemp(dir=tmp)
        if c.get("repo"):
            shutil.copytree(HERE.parent / "review/evals/repos" / c["repo"], repo, dirs_exist_ok=True)
        subprocess.run(["git", "init", "-q", repo], check=True)
        waited, start = [], time.time()
        try:
            found = plan(repo, c["task"], lambda: waited.append(1))
        except Exception as e:
            return c, None, f"error: {e}", 0
        return c, found, "plan" if found else "wait" if waited else "silent", time.time() - start

    with contextlib.redirect_stderr(io.StringIO()), ThreadPoolExecutor(6) as ex:
        results = list(ex.map(one, [c for c in cases for _ in range(a.n)]))
    bad = 0
    for c, found, did, _ in results:
        want = next(k for k in ("plan", "silent", "wait", "quiet", "either") if c.get(k))
        text = found[0].lower() if found else ""
        extra = [w for w in c.get("not", []) if w in text.split("for this task:")[-1]]
        lost = [w for w in c.get("has", []) if w not in text]
        if (did == "plan" if want == "quiet" else want != "either" and did != want) or extra or lost:
            bad += 1
            print(f"WRONG  {c['id']}: wanted {want}, got {did} {extra or ''} {'lacks ' + str(lost) if lost else ''}")
        if a.show and found:
            print(f"--- {c['id']}\n{found[0]}\n")
    spoke = [s for _, f, _, s in results if f] or [0]
    print(f"\n{len(results) - bad}/{len(results)} right   average {sum(spoke) / len(spoke):.1f}s when it plans")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
