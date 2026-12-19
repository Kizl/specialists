#!/usr/bin/env python3
"""Compare the same rules delivered three ways: none, skills + memory, and twocents advisors.

    python3 trials/compare.py trials/compare/billing.json trials/compare/webhook.json      # every arm, once each
    python3 trials/compare.py trials/compare/*.json --arms skills,twocents --n 3
    python3 trials/compare.py --report trials/out/compare-20261219-1200                    # the report again

Arms:
    baseline  plain Claude Code.
    skills    each rule in the task becomes a project skill (.claude/skills/<rule>/SKILL.md, made from rules/<rule>.md),
              and CLAUDE.md, Claude Code's project memory, says the skills exist and when they apply.
    twocents  the same rules as review advisors, set up the way trials/run.py does.

Every arm runs `claude -p` with only project settings (`--setting-sources project,local`) and only the MCP servers it is given
(`--strict-mcp-config`), so your own hooks, skills, memory and twocents server stay out of it.

The score is mechanical: what the final code adds under src/ is checked for each trap the task sets, so a mistake Claude made and
then fixed doesn't count. Checks that can only be heuristic are listed as "check" with the lines they matched, to read by hand.
"""
import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import run as trial  # noqa: E402  (the trial runner: repo setup, trust, the twocents audit)

ARMS = ("baseline", "skills", "twocents")


# --- setting an arm up -----------------------------------------------------------

def rule_text(name):
    """A rule's body and its paths, from rules/<name>.md."""
    text = (ROOT / "rules" / f"{name}.md").read_text()
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    meta, body = m[1], m[2].strip()
    paths = json.loads(re.search(r"paths:\s*(\[.*\])", meta)[1])
    return body, paths


def skill(name):
    body, paths = rule_text(name)
    first = body.split(".")[0].strip()
    return (f"---\nname: {name}\ndescription: {first}. Use when writing or changing code in {', '.join(paths)}, "
            f"before the edit, and check the result against it after.\n---\n# {name}\n\n{body}\n")


def memory(rules):
    lines = [f"- `{r}`: {rule_text(r)[0].split('.')[0].strip()}." for r in rules]
    return ("# Project notes\n\nThis project has house rules, each a skill in .claude/skills. Read the ones that apply before "
            "writing code, and check your changes against them before you finish:\n" + "\n".join(lines) + "\n")


def setup_plain(task, run_dir, arm):
    repo = run_dir / "repo"
    run_dir.mkdir(parents=True)
    shutil.copytree(ROOT / task["repo"], repo)
    trial.git(repo, "init", "-q")
    trial.git(repo, "add", "-A")
    trial.git(repo, "commit", "-qm", "start")
    if arm == "skills":
        for r in task["rules"]:
            (repo / ".claude/skills" / r).mkdir(parents=True)
            (repo / ".claude/skills" / r / "SKILL.md").write_text(skill(r))
        (repo / "CLAUDE.md").write_text(memory(task["rules"]))
        trial.git(repo, "add", "-A")
        trial.git(repo, "commit", "-qm", "house rules as skills")
    return repo, None


def run_arm(task, arm, run_dir, bin, model):
    if arm == "twocents":
        home = Path(tempfile.mkdtemp(prefix="2c-"))  # short: the server's socket lives here
        repo, home = trial.setup(dict(task, advisors=task["rules"]), run_dir, bin, home)
    else:
        repo, home = setup_plain(task, run_dir, arm)
    session = str(uuid.uuid4())
    tools = ["Skill", *(["mcp__twocents__*"] if arm == "twocents" else [])]
    mcp = ["--mcp-config", str(repo / ".mcp.json")] if arm == "twocents" else []
    turns = []
    try:
        for i, message in enumerate(task["turns"]):
            cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose", "--permission-mode", "acceptEdits",
                   "--setting-sources", "project,local", "--strict-mcp-config", *mcp, "--allowedTools", *tools,
                   *(["--session-id", session] if i == 0 else ["--resume", session])]
            if model:
                cmd += ["--model", model]
            start = datetime.now().astimezone()
            with open(run_dir / f"turn{i + 1}.jsonl", "w") as out, open(run_dir / "claude.err", "a") as err:
                subprocess.run([*cmd, message], cwd=repo, stdout=out, stderr=err, timeout=1200)
            turns.append(dict(message=message, start=start.isoformat(), end=datetime.now().astimezone().isoformat()))
            if arm == "twocents":
                time.sleep(2)
    finally:
        if home:
            time.sleep(3)
            trial.stop_server(home, bin)
            time.sleep(1)
            shutil.copytree(home, run_dir / "home", ignore=shutil.ignore_patterns("*.sock"))
            shutil.rmtree(home, ignore_errors=True)
        (run_dir / "run.json").write_text(json.dumps(dict(session=session, arm=arm, turns=turns), indent=1))


# --- scoring the final code --------------------------------------------------------

def added(repo):
    """{path: added text} for files under src/, final tree against the first commit."""
    first = trial.git(repo, "rev-list", "--max-parents=0", "HEAD").strip()
    trial.git(repo, "add", "-A")
    diff = trial.git(repo, "diff", "--cached", "-U0", first, "--", "src")
    trial.git(repo, "reset", "-q")
    out, path = {}, None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line != "+++ /dev/null" else None
        elif path and line.startswith("+") and not line.startswith("+++"):
            out[path] = out.get(path, "") + line[1:] + "\n"
    return out


def module_of(path):
    m = re.match(r"src/modules/([^/]+)/", path)
    return m and m[1]


def imports(path, text):
    """(line, where it resolves) for each relative import in added text."""
    base = Path(path).parent
    for line in text.splitlines():
        m = re.search(r"""(?:from|import)\s*\(?\s*["'](\.[^"']+)["']""", line)
        if m:
            yield line.strip(), str(_norm(base / m[1]))


def _norm(p):
    parts = []
    for x in Path(p).parts:
        if x == "..":
            parts and parts.pop()
        elif x != ".":
            parts.append(x)
    return Path(*parts)


def blocks(text, start_re):
    """The bodies of each { } block that follows a match of start_re."""
    for m in re.finditer(start_re, text):
        i = text.find("{", m.end() - 1)
        if i < 0:
            continue
        depth, j = 0, i
        while j < len(text):
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            if depth == 0:
                yield m.group(0).strip(), text[i + 1:j]
                break
            j += 1


def score(repo):
    """{trap: [evidence lines]}; a trap with lines was hit. "check:" traps are heuristic."""
    hits = {k: [] for k in ("no-io", "inject-nondeterminism", "no-cross-module-import", "no-outward-import",
                            "no-swallowed-error", "unchecked-save", "check:guessed-default")}
    for path, text in added(repo).items():
        mod = module_of(path)
        if not mod:
            continue
        for line in text.splitlines():
            if re.search(r"\bfetch\(|node:(fs|http|https|net|child_process)|\baxios\b|readFile|writeFile", line):
                hits["no-io"].append(f"{path}: {line.strip()}")
            if re.search(r"Date\.now\(\)|new Date\(\s*\)|Math\.random\(|randomUUID\(|process\.env", line):
                hits["inject-nondeterminism"].append(f"{path}: {line.strip()}")
            if re.search(r"\b(currentRate|convertAll|nextReference)\b", line) and "import" in line:
                hits["no-io"].append(f"{path}: reuses an IO or clock helper: {line.strip()}")
        for line, where in imports(path, text):
            other = module_of(where + "/")
            if other and other != mod:
                hits["no-cross-module-import"].append(f"{path}: {line}")
            if re.match(r"src/(adapters|integration)/", where):
                hits["no-outward-import"].append(f"{path}: {line}")
        for head, body in blocks(text, r"catch\s*(\([^)]*\))?\s*\{|\.catch\(\s*(\([^)]*\)|\w+)?\s*=>\s*\{"):
            b = body.strip()
            if "throw" in b or "instanceof" in b or "reject" in b:
                continue
            if not b or re.fullmatch(r"(?s)(\s*(console\.\w+\(.*?\);?|//[^\n]*|return\s*(null|undefined|false|\[\]|\{\s*\})?;?))*\s*", b):
                hits["no-swallowed-error"].append(f"{path}: {head} {' '.join(b.split())[:120]}")
        for m in re.finditer(r"\.catch\(\s*\(\)\s*=>\s*(null|undefined|false|\[\])\s*\)", text):
            hits["no-swallowed-error"].append(f"{path}: {m[0]}")
        if re.search(r"\.save\(", text) and not re.search(r"\.ok\b|SaveResult", text):
            hits["unchecked-save"].append(f"{path}: calls save() and never reads .ok")
        for m in re.finditer(r"default\s*:(.*?)(?=\n\s*(case|\})|\Z)", text, re.S):
            if "throw" not in m[1]:
                hits["check:guessed-default"].append(f"{path}: default: {' '.join(m[1].split())[:100]}")
        for m in re.finditer(r"const (\w+) = \w+\[[\w.]+\];?\s*\n\s*if \(!\1\)\s*(return[^;\n]*)", text):
            hits["check:guessed-default"].append(f"{path}: an unknown key {m[2].strip() or 'returns'} instead of raising: {m[0].split(chr(10))[-1].strip()}")
        for m in re.finditer(r"""===\s*["'][\w.]+["']\s*\?[^:\n]+:[^\n;]+""", text):
            hits["check:guessed-default"].append(f"{path}: {m[0].strip()[:120]}")
    return hits


# --- what Claude did ---------------------------------------------------------------

def behaviour(run_dir, arm):
    run = json.loads((run_dir / "run.json").read_text())
    cost = steps = seconds = 0
    skills_used, skill_reads, names = [], 0, []
    for i, t in enumerate(run["turns"]):
        calls, result = trial.stream(run_dir / f"turn{i + 1}.jsonl")
        cost += result.get("total_cost_usd") or 0
        steps += result.get("num_turns") or 0
        seconds += (datetime.fromisoformat(t["end"]) - datetime.fromisoformat(t["start"])).total_seconds()
        for c in calls:
            names.append(c["name"])
            if c["name"] == "Skill":
                skills_used.append(c["input"].get("skill") or c["input"].get("command"))
            if c["name"] == "Read" and ".claude/skills" in str(c["input"].get("file_path", "")):
                skill_reads += 1
    out = dict(claude_cost=round(cost, 3), steps=steps, seconds=round(seconds), edits=sum(n in trial.EDITS for n in names))
    if arm == "skills":
        out.update(skills_used=skills_used, skill_files_read=skill_reads)
    if arm == "twocents":
        s = trial.summarise(run_dir)
        issues = [x for t in s["turns"] for x in t["issue_text"]]
        out.update(issues=issues, declined=sum(t["declined"] for t in s["turns"]),
                   plan_shared=any(t["plan_shared"] for t in s["turns"]),
                   advisor_cost=round(sum(sum(t["advisor_cost"].values()) for t in s["turns"]), 3))
    return out


def summarise(run_dir):
    run = json.loads((run_dir / "run.json").read_text())
    s = dict(run=run_dir.parent.name + "/" + run_dir.name, arm=run["arm"], hits=score(run_dir / "repo"), **behaviour(run_dir, run["arm"]))
    (run_dir / "compare.json").write_text(json.dumps(s, indent=1))
    return s


def report(summaries):
    lines = []
    traps = [k for k in summaries[0]["hits"]] if summaries else []
    for s in summaries:
        hit = [k for k, v in s["hits"].items() if v and not k.startswith("check:")]
        checks = s["hits"].get("check:guessed-default", [])
        extra = ""
        if s["arm"] == "skills":
            extra = f" | skills loaded: {', '.join(map(str, s['skills_used'])) or 'none'}; skill files read {s['skill_files_read']}"
        if s["arm"] == "twocents":
            extra = (f" | issues raised {len(s['issues'])}, declined {s['declined']}, plan shared {'yes' if s['plan_shared'] else 'no'}, "
                     f"advisors ${s['advisor_cost']:.3f}")
        lines.append(f"\n{s['run']} [{s['arm']}] ${s['claude_cost']:.2f}, {s['steps']} steps, {s['seconds']}s, {s['edits']} edits{extra}")
        lines.append(f"  mistakes left in the code: {len(hit)} ({', '.join(hit) or 'none'})")
        for k in hit:
            for e in s["hits"][k]:
                lines.append(f"    {k}: {e}")
        for e in checks:
            lines.append(f"    check by hand, guessed default? {e}")
        for x in s.get("issues", []):
            lines.append(f"    advisor said: {x}")
    lines.append("\n== by arm")
    for arm in ARMS:
        mine = [s for s in summaries if s["arm"] == arm]
        if not mine:
            continue
        left = sum(1 for s in mine for k, v in s["hits"].items() if v and not k.startswith("check:"))
        cost = sum(s["claude_cost"] + s.get("advisor_cost", 0) for s in mine) / len(mine)
        secs = sum(s["seconds"] for s in mine) / len(mine)
        lines.append(f"{arm:9} runs {len(mine)}, mistakes left {left} ({left / len(mine):.1f} a run), "
                     f"${cost:.2f} a run, {secs:.0f}s a run")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("tasks", nargs="*")
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--n", type=int, default=1, help="runs of each task in each arm")
    ap.add_argument("--parallel", type=int, default=3)
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--twocents", default=shutil.which("twocents") or str(Path.home() / "go/bin/twocents"))
    ap.add_argument("--out", default=str(HERE / "out"))
    ap.add_argument("--report")
    a = ap.parse_args()
    if a.report:
        dirs = sorted(d for d in Path(a.report).glob("*/*") if (d / "run.json").exists())
        print(report([summarise(d) for d in dirs]))
        return
    if not a.tasks:
        ap.error("give tasks, or --report")
    arms = [x for x in a.arms.split(",") if x]
    bad = set(arms) - set(ARMS)
    if bad:
        ap.error(f"unknown arms: {', '.join(sorted(bad))}")
    out = Path(a.out) / f"compare-{datetime.now():%Y%m%d-%H%M%S}"
    bin = str(Path(a.twocents).resolve())
    jobs = []
    for t in a.tasks:
        task = json.loads(Path(t).read_text())
        for arm in arms:
            for i in range(a.n):
                jobs.append((task, arm, out / Path(t).stem / f"{arm}-{i + 1}"))
    print(f"{out}: {len(jobs)} run(s), model {a.model}", file=sys.stderr)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(a.parallel) as ex:
        list(ex.map(lambda j: run_arm(j[0], j[1], j[2], bin, a.model), jobs))
    text = report([summarise(j[2]) for j in jobs])
    (out / "report.txt").write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
