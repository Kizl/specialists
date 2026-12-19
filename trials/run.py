#!/usr/bin/env python3
"""Run whole Claude Code sessions with advisors on, and report what happened.

    python3 trials/run.py trials/scenarios/library.json            # one run
    python3 trials/run.py trials/scenarios/library.json --n 3      # three, two at a time
    python3 trials/run.py --report trials/out/library-20261216-1712  # the report again, from a finished trial

Each run gets a fresh copy of the scenario's repo (or an empty one), its own twocents home, and the advisors as install.sh prints them.
It sends the scenario's messages to `claude -p` one turn at a time, then reads what happened from three places: Claude's own output (its
tool calls and cost), the twocents audit (events, findings, deliveries, outcomes) and the twocents log (what each advisor did and spent).

This spends real money: Claude's turns, and the advisors' model calls. Runs are kept in trials/out (ignored by git).

A scenario is JSON:
    {"repo": "agents/review/evals/repos/shop",   # copied into the run; leave it out for an empty project
     "advisors": ["prior-art", "logic-io"],       # names from install.sh
     "share": {"module-boundaries": ["context"]}, # optional: consent beyond install.sh's
     "turns": ["Build ...", "Now ..."],           # what the user says, in order
     "tools": ["Bash(python3:*)"]}                # tools allowed besides edits and twocents's own
"""
import argparse
import json
import os
import pty
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EDITS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
TOOL = "mcp__twocents__"


# --- setting a run up -----------------------------------------------------------

def advisor_configs():
    """The advisors exactly as install.sh prints them, so a trial runs what a user would."""
    text = (ROOT / "install.sh").read_text()
    out = {}
    for name, body in re.findall(r'^\s*"([\w-]+)":\s*(\{"command".*?\})\s*,?\s*$', text, re.M):
        out[name] = json.loads(body.replace("$here", str(ROOT)))
    return out


def hooks(home, bin):
    run = lambda event: f"TWOCENTS_HOME={home} {bin} hook claude {event}"
    return {"hooks": {
        "PostToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": run("post-tool-use"), "timeout": 10}]}],
        "PreToolUse": [{"matcher": f"{TOOL}.*", "hooks": [{"type": "command", "command": run("pre-tool-use"), "timeout": 5}]}],
        "Stop": [{"hooks": [{"type": "command", "command": run("stop-required"), "timeout": 120}]},
                 {"hooks": [{"type": "command", "command": run("stop-rest"), "timeout": 120, "asyncRewake": True}]}],
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": run("user-prompt-submit"), "timeout": 10}]}]},
        "env": {"TWOCENTS_HOME": str(home)}}


def git(d, *a):
    return subprocess.run(["git", "-C", str(d), "-c", "user.name=trial", "-c", "user.email=trial@example.com", *a],
                          check=True, capture_output=True, text=True).stdout


def setup(scenario, run_dir, bin, home=None):
    """home defaults to run_dir/home. Pass a short one when run_dir is deep: a unix socket's path is capped (104 bytes on macOS)."""
    repo, home = run_dir / "repo", Path(home or run_dir / "home")
    run_dir.mkdir(parents=True, exist_ok=True)
    home.mkdir(parents=True, exist_ok=True)
    if scenario.get("repo"):
        shutil.copytree(ROOT / scenario["repo"], repo)
    else:
        repo.mkdir()
        (repo / "README.md").write_text("# project\n")
    git(repo, "init", "-q")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "start", "--allow-empty")
    known = advisor_configs()
    missing = [a for a in scenario["advisors"] if a not in known]
    if missing:
        raise SystemExit(f"not in install.sh: {', '.join(missing)}")
    advisors = {}
    for name in scenario["advisors"]:
        a = dict(known[name])
        if name in scenario.get("share", {}):
            a["share"] = sorted(set(a.get("share", [])) | set(scenario["share"][name]))
        advisors[name] = a
    config = {"rules": {"enabled": False}, "advisors": advisors, **scenario.get("twocents", {})}
    (repo / ".twocents").mkdir()
    (repo / ".twocents/config.json").write_text(json.dumps(config, indent=1))
    (repo / ".claude").mkdir()
    (repo / ".claude/settings.json").write_text(json.dumps(hooks(home, bin), indent=1))
    (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"twocents": {"command": bin, "args": ["mcp"], "env": {"TWOCENTS_HOME": str(home)}}}}, indent=1))
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "connect twocents")
    trust(repo, home, bin)
    return repo, home


def trust(repo, home, bin):
    """Approve the repo's config for this run's home only. `twocents trust` asks on a terminal."""
    leader, follower = pty.openpty()
    p = subprocess.Popen([bin, "trust", str(repo)], stdin=follower, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         env={**os.environ, "TWOCENTS_HOME": str(home)})
    os.write(leader, b"y\n" * 5)
    out = p.communicate(timeout=30)[0].decode(errors="replace")
    os.close(leader), os.close(follower)
    if "Approved" not in out and "nothing to approve" not in out:
        raise RuntimeError(f"trust failed: {out[-300:]}")


def stop_server(home, bin):
    """Stop the twocents server this run's hooks started. Its home is the run's own, so it is ours."""
    r = subprocess.run([bin, "status"], capture_output=True, text=True, env={**os.environ, "TWOCENTS_HOME": str(home)})
    try:
        pid = json.loads(r.stdout).get("pid")
    except ValueError:
        return
    if pid:
        try:
            os.kill(int(pid), 15)
        except OSError:
            pass


# --- running it ------------------------------------------------------------------

def run_one(scenario, run_dir, bin, model):
    repo, home = setup(scenario, run_dir, bin)
    session = str(uuid.uuid4())
    tools = [f"{TOOL}*", *scenario.get("tools", [])]
    turns = []
    try:
        for i, message in enumerate(scenario["turns"]):
            cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits",
                   "--allowedTools", *tools, *(["--session-id", session] if i == 0 else ["--resume", session])]
            if model:
                cmd += ["--model", model]
            start = datetime.now().astimezone()
            with open(run_dir / f"turn{i + 1}.jsonl", "w") as out, open(run_dir / "claude.err", "a") as err:
                subprocess.run([*cmd, message], cwd=repo, stdout=out, stderr=err, timeout=scenario.get("turn_timeout", 1200))
            turns.append(dict(message=message, start=start.isoformat(), end=datetime.now().astimezone().isoformat()))
            time.sleep(2)  # what advisors send after the turn ends is part of it
    finally:
        time.sleep(3)
        stop_server(home, bin)
        (run_dir / "run.json").write_text(json.dumps(dict(session=session, turns=turns), indent=1))
    return run_dir


# --- reading what happened -------------------------------------------------------------

def stream(path):
    """Claude's side of a turn: its tool calls in order, and the result line."""
    calls, result = [], {}
    for line in open(path) if path.exists() else []:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("type") == "assistant":
            for c in m.get("message", {}).get("content", []):
                if c.get("type") == "tool_use":
                    calls.append(dict(name=c["name"], input=c.get("input", {})))
        elif m.get("type") == "result":
            result = m
    return calls, result


def records(home):
    out = []
    for f in sorted((home / "audit").glob("*.jsonl")):
        out += [json.loads(l) for l in open(f) if l.strip()]
    return out


def advisor_log(home):
    """(time, advisor, data) for each line an advisor logged."""
    out = []
    log = home / "twocents.log"
    for line in open(log) if log.exists() else []:
        m = re.match(r"(\S+ \S+) advisor ([\w-]+): (\{.*)", line)
        if m:
            try:
                out.append((datetime.strptime(m[1], "%Y/%m/%d %H:%M:%S").astimezone(), m[2], json.loads(m[3])))
            except ValueError:
                pass
    return out


def within(t, turn, nxt):
    """Whether a time belongs to a turn: from its start until the next turn starts."""
    return datetime.fromisoformat(turn["start"]) <= t and (nxt is None or t < datetime.fromisoformat(nxt["start"]))


def summarise(run_dir):
    run = json.loads((run_dir / "run.json").read_text())
    home = run_dir / "home"
    recs = [dict(r, when=datetime.fromisoformat(r["time"])) for r in records(home)]
    logs = advisor_log(home)
    turns = []
    for i, t in enumerate(run["turns"]):
        nxt = run["turns"][i + 1] if i + 1 < len(run["turns"]) else None
        calls, result = stream(run_dir / f"turn{i + 1}.jsonl")
        names = [c["name"] for c in calls]
        first_edit = next((j for j, n in enumerate(names) if n in EDITS), None)
        shared = [j for j, n in enumerate(names) if n == f"{TOOL}share_context"]
        mine = [r for r in recs if within(r["when"], t, nxt)]
        findings = [r for r in mine if r["t"] == "finding" and r.get("decision", "kept") == "kept"]
        promised = [f for f in findings if f.get("rule") == "researching"]
        research_came = [f for f in findings if f.get("advisor") == "prior-art" and f.get("rule") not in ("researching", "look-first")]
        cost = Counter()
        bursts = superseded = 0
        for when, advisor, d in logs:
            if within(when, t, nxt):
                cost[advisor] += d.get("cost") or 0
                bursts += d.get("review") == "burst"
                superseded += "superseded" in d
        turns.append(dict(
            message=t["message"], claude_cost=result.get("total_cost_usd"), claude_turns=result.get("num_turns"),
            seconds=round((datetime.fromisoformat(t["end"]) - datetime.fromisoformat(t["start"])).total_seconds()),
            edits=sum(n in EDITS for n in names),
            plan_shared=bool(shared), plan_before_code=bool(shared) and (first_edit is None or shared[0] < first_edit),
            waited=names.count(f"{TOOL}wait_for_advice"), declined=names.count(f"{TOOL}decline"), consulted=names.count(f"{TOOL}consult"),
            asked_to_wait=bool(promised), waited_when_asked=bool(promised) and f"{TOOL}wait_for_advice" in names,
            empty_promise=bool(promised) and not research_came,
            notes=Counter(f"{f['advisor']}/{f['rule']}" for f in findings if f.get("kind") == "note"),
            issues=Counter(f"{f['advisor']}/{f['rule']}" for f in findings if f.get("kind") == "issue"),
            outcomes=Counter(r.get("outcome") for r in mine if r["t"] == "outcome"),
            advisor_cost={a: round(c, 4) for a, c in cost.items() if c},
            bursts_merged=bursts, reviews_superseded=superseded,
            issue_text=[f"{f['advisor']}/{f['rule']} {f.get('file', '')}: {' '.join(f.get('message', '').split())[:200]}" for f in findings if f.get("kind") == "issue"]))
    summary = dict(run=run_dir.name, session=run["session"], turns=turns)
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=1, default=dict))
    return summary


# --- the report ------------------------------------------------------------------------

def rate(xs):
    xs = list(xs)
    return f"{sum(xs)}/{len(xs)}" if xs else "-"


def report(summaries):
    lines = []
    for s in summaries:
        lines.append(f"\n== {s['run']}")
        for i, t in enumerate(s["turns"], 1):
            lines.append(f"turn {i}: {t['message'][:90]}")
            lines.append(f"  claude ${t['claude_cost'] or 0:.2f}, {t['claude_turns']} steps, {t['seconds']}s, {t['edits']} edits | "
                         f"plan shared {'before code' if t['plan_before_code'] else 'after code' if t['plan_shared'] else 'no'} | "
                         f"wait_for_advice {t['waited']}x | declined {t['declined']} | consulted {t['consulted']}")
            if t["asked_to_wait"]:
                lines.append(f"  prior-art asked it to wait: {'waited' if t['waited_when_asked'] else 'did not wait'}"
                             + ("; nothing came of it" if t["empty_promise"] else ""))
            for kind in ("notes", "issues"):
                if t[kind]:
                    lines.append(f"  {kind}: " + ", ".join(f"{k}" + (f" x{n}" if n > 1 else "") for k, n in sorted(t[kind].items())))
            if t["outcomes"]:
                lines.append("  outcomes: " + ", ".join(f"{k} {n}" for k, n in sorted(t["outcomes"].items())))
            for x in t["issue_text"]:
                lines.append(f"    - {x}")
            lines.append(f"  advisors ${sum(t['advisor_cost'].values()):.3f} " + json.dumps(t["advisor_cost"])
                         + (f" | bursts merged {t['bursts_merged']}, reviews dropped {t['reviews_superseded']}" if t["bursts_merged"] else ""))
    every = [t for s in summaries for t in s["turns"]]
    built = [t for t in every if t["edits"]]
    asked = [t for t in every if t["asked_to_wait"]]
    outcomes = sum((Counter(t["outcomes"]) for t in every), Counter())
    lines.append(f"\n== {len(summaries)} run(s), {len(every)} turn(s)")
    lines.append(f"plan shared: {rate(t['plan_shared'] for t in built)} turns that edited code; before the first edit: {rate(t['plan_before_code'] for t in built)}")
    lines.append(f"asked to wait: {len(asked)} turn(s); waited: {rate(t['waited_when_asked'] for t in asked)}; nothing came of it: {rate(t['empty_promise'] for t in asked)}")
    lines.append(f"issues raised: {sum(sum(Counter(t['issues']).values()) for t in every)}; outcomes: " + (", ".join(f"{k} {n}" for k, n in sorted(outcomes.items())) or "none"))
    lines.append(f"cost per run: claude ${sum(t['claude_cost'] or 0 for t in every) / max(len(summaries), 1):.2f}, "
                 f"advisors ${sum(sum(t['advisor_cost'].values()) for t in every) / max(len(summaries), 1):.3f}")
    per = defaultdict(float)
    for t in every:
        for a, c in t["advisor_cost"].items():
            per[a] += c
    lines.append("advisor cost per run: " + ", ".join(f"{a} ${c / max(len(summaries), 1):.3f}" for a, c in sorted(per.items(), key=lambda x: -x[1])))
    lines.append(f"bursts (counted once per review agent): edits reviewed with an earlier one {sum(t['bursts_merged'] for t in every)}, "
                 f"reviews dropped for a newer edit {sum(t['reviews_superseded'] for t in every)}")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("scenario", nargs="?")
    ap.add_argument("--n", type=int, default=1, help="runs")
    ap.add_argument("--parallel", type=int, default=2)
    ap.add_argument("--twocents", default=shutil.which("twocents") or str(Path.home() / "go/bin/twocents"), help="the twocents binary to run")
    ap.add_argument("--model", help="Claude's model, if not the default")
    ap.add_argument("--out", default=str(HERE / "out"))
    ap.add_argument("--report", help="a finished trial's folder: print its report again")
    a = ap.parse_args()
    if a.report:
        print(report([summarise(d) for d in sorted(Path(a.report).iterdir()) if (d / "run.json").exists()]))
        return
    if not a.scenario:
        ap.error("give a scenario, or --report")
    scenario = json.loads(Path(a.scenario).read_text())
    trial = Path(a.out) / f"{Path(a.scenario).stem}-{datetime.now():%Y%m%d-%H%M%S}"
    trial.mkdir(parents=True)
    bin = str(Path(a.twocents).resolve())
    version = subprocess.run([bin, "version"], capture_output=True, text=True).stdout.strip()
    print(f"{trial}: {a.n} run(s) of {Path(a.scenario).name} with {version}, {len(scenario['turns'])} turn(s) each", file=sys.stderr)
    with ThreadPoolExecutor(a.parallel) as ex:
        dirs = list(ex.map(lambda i: run_one(scenario, trial / f"run{i + 1}", bin, a.model), range(a.n)))
    text = report([summarise(d) for d in dirs])
    (trial / "report.txt").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
