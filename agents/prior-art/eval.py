#!/usr/bin/env python3
"""Replay tasks against the agent. Calls the model for every case.

  python3 eval.py [--n 3] [--only retry,cron] [--cases FILE --repo DIR]

A case lists what the agent must find: `reuse` (every symbol named) and `library` (any one named), `landscape`
(every product or project named in a web search; `any` for at least one of a list), or `silent` when it must say nothing. `waits`: it must hold off until the user says what is meant. `empty`: run in an empty repo. A web search on any other case counts
as noise. Anything else it says is printed as EXTRA for you to judge. Exits 1 on a miss, noise
or an error.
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
from prior_art import research  # noqa: E402

HERE = Path(__file__).parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--only")
    ap.add_argument("--cases", default=HERE / "evals/cases.jsonl")
    ap.add_argument("--repo")
    ap.add_argument("--parallel", type=int, default=6)
    a = ap.parse_args()
    cases = [json.loads(l) for l in open(a.cases) if l.strip()]
    if a.only:
        cases = [c for c in cases if c["id"] in a.only.split(",")]
    tmp = tempfile.mkdtemp()
    repo = a.repo or shutil.copytree(HERE / "evals/fixture", Path(tmp, "shop"))
    if not a.repo:
        subprocess.run(["git", "init", "-q", repo], check=True)

    def one(c):
        t = time.time()
        try:
            where = str(repo)
            if c.get("empty"):
                where = tempfile.mkdtemp(dir=tmp)
                subprocess.run(["git", "init", "-q", where], check=True)
            waited = []
            found = research(where, c["task"], wait=lambda: waited.append(1))
            if c.get("waits") and not waited:
                raise AssertionError("should have waited for an answer")
            return c, found, time.time() - t, None
        except Exception as e:
            return c, [], time.time() - t, e

    err = io.StringIO()
    with contextlib.redirect_stderr(err), ThreadPoolExecutor(a.parallel) as ex:
        results = list(ex.map(one, [c for c in cases for _ in range(a.n)]))
    want = got = quiet = noisy = extra = errors = 0
    times = {"spoke": [], "silent": []}
    for c, found, secs, e in results:
        if e:
            errors += 1
            print(f"ERROR  {c['id']}: {e}")
            continue
        names = {f["rule"].split("/", 1)[1] for f in found if f["rule"].startswith("reuse/")}
        libs = {f["rule"].split("/", 1)[1] for f in found if f["rule"].startswith("library/")}
        times["spoke" if found else "silent"].append(secs)
        if c.get("silent"):
            quiet, noisy = quiet + (not found), noisy + bool(found)
            if found:
                print(f"NOISE  {c['id']}: {sorted(names | libs)}")
            continue
        wide = " ".join(f["message"].lower() for f in found if f["rule"].startswith("landscape/"))
        for n in c.get("landscape", []):
            want, got = want + 1, got + (n in wide)
            if n not in wide:
                print(f"MISSED {c['id']}: {n}; " + ("the web search didn't name it" if wide else "no web search"))
        if c.get("any"):
            hit = any(n in wide for n in c["any"])
            want, got = want + 1, got + hit
            if not hit:
                print(f"MISSED {c['id']}: none of {c['any']}: {wide[:300] or 'no web search'}")
        if wide and "landscape" not in c:
            noisy += 1
            print(f"NOISE  {c['id']}: searched the web")
        need = [{s} for s in c.get("reuse", [])] + ([set(c["library"])] if c.get("library") else [])
        for s in need:
            want += 1
            if s & (names | libs):
                got += 1
            else:
                print(f"MISSED {c['id']}: {' or '.join(sorted(s))}; said {sorted(names | libs) or 'nothing'}")
        more = (names | libs) - set().union(*need)
        extra += len(more)
        if more:
            print(f"EXTRA  {c['id']}: " + "; ".join(f["message"][:150] for f in found if f["rule"].split("/", 1)[1] in more))
    cost = sum(json.loads(l).get("cost", 0) for l in err.getvalue().splitlines() if l.startswith("{"))
    avg = {k: f"{sum(v) / len(v):.0f}s" if v else "-" for k, v in times.items()}
    print(f"\nfound {got}/{want}   silent when it should be {quiet}/{quiet + noisy}   extra {extra}   errors {errors}"
          f"\ntime: {avg['spoke']} when it speaks, {avg['silent']} when it doesn't   cost ${cost / max(1, len(results)):.4f} per task")
    shutil.rmtree(tmp)
    sys.exit(bool(want - got or noisy or errors))


if __name__ == "__main__":
    main()
