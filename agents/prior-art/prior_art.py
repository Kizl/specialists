#!/usr/bin/env python3
"""Prior art: when a task starts, find what already exists before the agent builds its own.

    python3 prior_art.py                        # stdio: twocents starts it per project
    python3 prior_art.py --http 127.0.0.1:7610  # one service for every session
    python3 prior_art.py --start consider       # only tell the agent to look first; research nothing

When triage finds a task worth researching, prior-art tells the coding agent at once. With --start wait (the default) it
researches in the background and asks the agent to call wait_for_advice before it builds; with --start consider it only
asks the agent to look for prior art itself, which is instant and costs nothing more.

1. Triage: one small model call decides whether the task builds something worth researching. Most don't.
2. Search: a read-only agent looks through the repo for code that already does it. If the task is to build a whole
   system or feature that others have built, a second agent searches the web for products, projects and libraries.
   It sees only a generic question, never the task or the repo.
3. Check: code, not the model, confirms each claim. A quoted line must be in the file it names; a library must
   be in its package registry; a link must open, and a GitHub project's state comes from GitHub.
   Anything that can't be confirmed is dropped.

Triage runs while twocents waits, so a task that needs no research costs one quick call. Steps 2 and 3 take up to two
minutes, so they run in the background: the coding agent starts at once, and what is found reaches it with its next step.
A question the agent asks (consult) is answered in full before it goes on, and so is everything under a twocents older than
0.5.0, which can't take advice sent later.
"""
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit import UNCLEAR, Agent, Tasks, ask, in_git, list_files, log, parse, why  # noqa: E402
from twocents_advisor import Advice  # noqa: E402

MODEL = os.environ.get("PRIOR_ART_MODEL", "claude-haiku-5-5")
WEB_TIMEOUT = 110  # seconds; twocents gives up after 150
MAX_FINDS = 3
MAX_OPTIONS = 6
FEW_STARS = 100  # below this a GitHub project is unproven: at most one is passed on, last and marked
WEB_MODEL = os.environ.get("PRIOR_ART_WEB_MODEL", MODEL)
MANIFESTS = {"package.json": "npm", "pyproject.toml": "pypi", "requirements.txt": "pypi", "go.mod": "go"}

TRIAGE = """A coding agent was just given the task below. Decide whether it should look at what already exists before it starts.

Research is worth it only when the task means writing NEW logic that this repo or a library may already have: a helper,
parser, client, queue, retry, cache, validation, formatting, scheduling, crypto, date math and so on.
It is also worth it when the task is to build, design or plan a whole service, product or feature, or asks what already exists.
It is not worth it for: fixing or debugging existing code, renames, moving or deleting code, config, docs, tests, questions,
styling, a one-line change, or a follow-up such as "yes, do it". A message that gives background, direction or an opinion is not a
task, even if it mentions something being built.

<project ecosystem="%(ecosystem)s">
Dependencies: %(deps)s
Files:
%(files)s
</project>

<task>
%(task)s
</task>

Reply with ONLY this JSON, no prose:
{"research": true|false,
 "unclear": true|false,
 "needs": ["<each piece of new logic the task needs, in a few generic words>"],
 "library": null or {"name": "<exact package name in the %(ecosystem)s registry>", "for": "<which need>"},
 "landscape": null or "<a question for a web search>"}

%(unclear)s

`library`: only for a problem that is easy to get subtly wrong and has a well-established answer (cron parsing, date and
time zone math, CSV, semver, markdown, auth, rate limiting across processes). Use null when a few lines or the standard library will
do, when an existing dependency already covers it, or when the task says to write it by hand.

`landscape`: only when the task is to build, design or plan a whole service, product or substantial feature of a kind that
others have built (a job queue, a feature-flag service, a chat backend, search), or asks what exists. Not for a function, an endpoint or a
change to existing code, and not when the task says what to adopt or that the decision is made. Write it as one generic question that names the kind of system, what
it is for, and the language or platform if given, in under 25 words: not how to build it. It goes to a web search: leave out names of people, companies,
customers, internal projects and files, and anything confidential.%(asked)s%(earlier)s"""

SEARCH = """A coding agent is about to do the task below in this repository. Find code ALREADY HERE that does part of it, so the
agent reuses it and doesn't write it again. You can only read and search.

<task>
%(task)s
</task>

What the task needs: %(needs)s

Files:
%(files)s

Search by meaning, not just by name: the existing code may be called something else. Open a file before you report it. Report only
code the agent could call or extend for this task. Do not report: code that is merely similar, types it would obviously
see, the file it was told to change, test code, or anything the task already names. Finding nothing is a normal answer.

Reply with ONLY a JSON array, at most %(max)d items, best first:
[{"file": "<repo-relative path>", "symbol": "<function, class or constant>", "line": "<its declaration line, copied exactly>",
  "does": "<what it does, one sentence, including a limit the agent should know>", "use": "<how to use it for this task, one sentence>",
  "fit": "exact|partial"}]"""


LANDSCAPE = """Someone is about to build this: %(question)s

Find what already exists, so they can decide whether to adopt, buy or build. Start from the options people in this field know best: use what
you know to pick names, then search to confirm each one and its current state. Then search for others, including ones made for this exact use. Cover:
1. hosted products and cloud services that do it;
2. established open source projects that do all or most of it;
3. the standard library or store for the hard part, or a well-known write-up of how a company solved it.

Established means real users: skip personal projects, demos, templates and tutorials. If a well-known option is deprecated or dead, include it and say
so. Don't pad the list: three relevant options beat six loose ones. State only what the results show.

Reply with ONLY this JSON, no prose:
{"options": [{"name": "<name>", "kind": "product|open source|library|write-up", "url": "<for code, its own https://github.com/owner/repo;
   otherwise its own https page. Never an article or directory about it>",
   "fit": "<what it covers, one short sentence>", "gap": "<why it might not suit this use, one short sentence>"}]}
At most %(max)d options, best first."""


# --- what the project looks like -------------------------------------------

def show(files, limit=400):
    """Shallow paths first, so a huge repo still shows its shape."""
    top = sorted(sorted(files, key=lambda f: (f.count("/"), f))[:limit])
    return "\n".join(top) + (f"\n... and {len(files) - limit} more" if len(files) > limit else "")


def manifest(root, files):
    """(file, ecosystem, dependency names) for the manifest nearest the root."""
    for f in sorted((f for f in files if os.path.basename(f) in MANIFESTS), key=lambda f: f.count("/")):
        kind = MANIFESTS[os.path.basename(f)]
        text = Path(root, f).read_text(errors="replace")
        if kind == "npm":
            try:
                d = json.loads(text)
            except ValueError:
                continue
            deps = [n for k in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies") for n in d.get(k) or {}]
        elif kind == "go":
            deps = re.findall(r"^(?:require )?\s*([\w.-]+\.[\w.-]+/\S+) v", text, re.M)
        else:
            deps = re.findall(r"^\s*[\"']?([A-Za-z][\w.-]+)\s*(?:\[[^\]]*\])?\s*(?:[<>=~!]=?)", text, re.M)
        return f, kind, deps
    return "", "unknown", []


def new_code(root):
    """Lines that aren't committed yet: what the agent, or the user, has written so far."""
    def git(*args):
        return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, errors="replace").stdout
    added = [l[1:] for l in git("diff", "HEAD", "--unified=0").splitlines() if l.startswith("+") and not l.startswith("+++")]
    for f in git("ls-files", "--others", "--exclude-standard").splitlines()[:200]:
        p = Path(root, f)
        if p.is_file() and p.stat().st_size < 200_000:
            added += p.read_text(errors="replace").splitlines()
    return "\n".join(added)


def mentions(text, name):
    return len(re.findall(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text))


# --- checks: code decides what is true --------------------------------------

def names_symbol(task, name):
    """Whether the task refers to this symbol, as opposed to using the same ordinary word."""
    n = re.escape(name)
    coded = re.search(r"[a-z][A-Z]|_", name)  # camelCase or snake_case is never ordinary prose
    return bool(re.search(rf"(?<!\w){n}(?!\w)" if coded else rf"[`.]{n}[`(]|(?<!\w){n}\(", task))


def is_declaration(line, name):
    """More than the bare name: a symbol alone would match any mention of it."""
    return name in line and len(line) >= len(name) + 4


def check_find(root, find, task):
    """The find as advice if its file, symbol and quoted line are real, else None and why."""
    if not isinstance(find, dict):
        return None, "not an object"
    file, symbol, line = (str(find.get(k) or "").strip() for k in ("file", "symbol", "line"))
    base = Path(root).resolve()
    path = (base / file).resolve()
    if not file or base not in path.parents or not path.is_file():
        return None, f"no such file: {file}"
    name = re.split(r"[.#(]", symbol.rstrip("()"))[-1].strip()
    quoted = " ".join(line.split())
    if not name or not is_declaration(quoted, name):
        return None, f"{symbol}: the quoted line doesn't name it"
    at = next((i for i, l in enumerate(path.read_text(errors="replace").splitlines(), 1) if quoted in " ".join(l.split())), 0)
    if not at:
        return None, f"{symbol}: the quoted line isn't in {file}"
    if names_symbol(task, name):
        return None, f"{symbol}: the task already names it"
    rel = path.relative_to(base).as_posix()
    return dict(rule=f"reuse/{name}", ref=rel, message=f"`{symbol}` ({rel}:{at}) already exists: {find.get('does', '')}",
                fix=str(find.get("use") or ""), confidence=0.9 if find.get("fit") == "exact" else 0.75), ""


def fetch(url):
    with urllib.request.urlopen(url, timeout=8) as r:
        return json.load(r)


def check_library(name, kind):
    """Facts from the package registry, or None if the package isn't there or is deprecated."""
    q = urllib.parse.quote(name, safe="@/")
    try:
        if kind == "npm" and re.fullmatch(r"(@[\w.-]+/)?[\w.-]+", name):
            d = fetch(f"https://registry.npmjs.org/{q.replace('/', '%2F')}")
            latest = d["dist-tags"]["latest"]
            v = d["versions"][latest]
            if v.get("deprecated"):
                return None
            return dict(version=latest, released=d["time"][latest][:10], license=v.get("license") or "unknown")
        if kind == "pypi" and re.fullmatch(r"[\w.-]+", name):
            d = fetch(f"https://pypi.org/pypi/{q}/json")
            i = d["info"]
            when = max((u["upload_time"] for u in d["urls"]), default="")
            return dict(version=i["version"], released=when[:10], license=(i.get("license_expression") or i.get("license") or "unknown")[:40])
        if kind == "go" and re.fullmatch(r"[\w.~-]+(/[\w.~-]+)+", name):
            d = fetch("https://proxy.golang.org/%s/@latest" % re.sub("[A-Z]", lambda m: "!" + m[0].lower(), q))
            return dict(version=d["Version"], released=d["Time"][:10], license="unknown")
    except (urllib.error.URLError, OSError, KeyError, ValueError, TypeError):
        pass
    return None


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


def opens(url):
    """Whether a link from the web is real. Public https hosts only, and redirects aren't followed."""
    u = urllib.parse.urlsplit(url)
    try:
        if u.scheme != "https" or not u.hostname or u.username or u.port not in (None, 443):
            return False
        if not all(ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in socket.getaddrinfo(u.hostname, 443)):
            return False
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; prior-art)"})
        urllib.request.build_opener(NoRedirect).open(req, timeout=8).close()
        return True
    except urllib.error.HTTPError as e:
        return e.code not in (404, 410)  # many sites refuse scripts; that still shows the page is there
    except (OSError, ValueError):
        return False


def check_option(o):
    """One line about an option, with its link, or None if the link isn't real."""
    if not isinstance(o, dict) or not o.get("name"):
        return None
    url, facts, unproven = str(o.get("url") or "").strip(), "", False
    m = re.fullmatch(r"https://github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?(?:[/#?].*)?", url)
    if m:
        try:
            d = fetch(f"https://api.github.com/repos/{m[1]}/{m[2]}")
            facts = f"; {d['stargazers_count']} stars, last push {d['pushed_at'][:10]}, license {(d.get('license') or {}).get('spdx_id') or 'none stated'}"
            facts += ", ARCHIVED" if d.get("archived") else ""
            unproven = d["stargazers_count"] < FEW_STARS
            facts += ", unproven" if unproven else ""
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None  # any other refusal is usually the rate limit: keep it, without the facts
        except (OSError, KeyError, ValueError):
            pass
    if not facts and not opens(url):
        return None
    line = f"{o['name']} ({o.get('kind') or 'option'}{facts}) {url}: {o.get('fit') or ''}"
    return dict(url=url, unproven=unproven, line=line + (f" Gap: {o['gap']}" if o.get("gap") else ""))


def landscape(question):
    """What already exists in the world for a problem, as one finding, or None. Returns (finding, cost)."""
    text, cost = ask(LANDSCAPE % dict(question=question, max=MAX_OPTIONS), tools="WebSearch", timeout=WEB_TIMEOUT, model=WEB_MODEL)
    d = parse(text, "{", "}")
    options = d.get("options") if isinstance(d.get("options"), list) else []
    with ThreadPoolExecutor(MAX_OPTIONS) as ex:
        good = [c for c in ex.map(check_option, options[:MAX_OPTIONS]) if c]
    good = [c for c in good if not c["unproven"]] + [c for c in good if c["unproven"]][:1]
    if not good:
        return None, cost
    slug = re.sub(r"[^a-z0-9]+", "-", question.lower())[:40].strip("-")
    return dict(rule=f"landscape/{slug}", ref=good[0]["url"], confidence=0.85,
                message="Others have built this. Found by web search:\n" + "\n".join(f"    * {c['line']}" for c in good),
                fix="Before you design or build, tell the user whether to adopt, buy or build, and why. Check anything you rely on."), cost


_asked, _lock = {}, threading.Lock()  # session -> {question: Future}


def landscape_once(session, question):
    """A session asks about the same thing more than once: at the start, then through consult. Search once."""
    with _lock:
        mine = _asked.setdefault(session, {})
        first = question not in mine
        job = mine.setdefault(question, Future())
    if not first:
        return job.result(timeout=WEB_TIMEOUT + 20), 0
    try:
        found, cost = landscape(question)
    except BaseException as e:
        with _lock:
            mine.pop(question)  # let a later event try again
        job.set_exception(e)
        raise
    job.set_result(found)
    return found, cost


# --- the workflow ------------------------------------------------------------

EARLIER = """

Already researched earlier in this session, and told to the agent:
%s
If this message carries on that work (answers a question about it, picks an option, adds a constraint or a detail) and needs nothing
new, `research` is false. It is true only for new logic or a new system that wasn't researched above."""


def research(root, task, session="", wait=None, background=None, earlier=(), noted=None):
    """Findings for a task, as a list of dicts with rule, ref, message, fix and confidence. If the task could mean quite
    different things, calls wait() and finds nothing: what exists for the wrong meaning is noise.

    With background, triage happens now and the search is handed to background(search, plan), where search() returns the
    findings; research then returns [].

    earlier: (task, needs) pairs already researched in this session, so a reply about the same work isn't researched again.
    noted(plan) is called when this task is researched."""
    start, task = time.time(), task.strip()[:6000]
    if len(task.split()) < 4 or task.startswith("/"):
        why("skipped: the task is a slash command or under four words")
        return []
    repo = in_git(root)  # sessions also start in places like the home folder, which must not be searched
    before = new_code(root) if repo else ""
    files = list_files(root) if repo else []
    man, kind, deps = manifest(root, files)
    with _lock:
        asked = list(_asked.get(session, {})) if session else []
    text, cost = ask(TRIAGE % dict(ecosystem=kind, deps=", ".join(deps[:80]) or "none", files=show(files) or "none yet", task=task, unclear=UNCLEAR,
                                   asked="\nAlready asked in this session; if one covers the task, repeat it word for word:\n"
                                         + "\n".join(f"- {q}" for q in asked) if asked else "",
                                   earlier=EARLIER % "\n".join(f"- {' '.join(t.split())[:300]} (looked for: {'; '.join(map(str, n))})" for t, n in earlier[-3:])
                                   if earlier else ""))
    plan = parse(text, "{", "}")
    trace = dict(task=task[:80], needs=plan.get("needs"), triage_s=round(time.time() - start, 1), cost=cost)
    if plan.get("research") is not True:
        why("checked: triage found nothing worth looking up for this task")
        log(**trace, found=[])
        return []
    if plan.get("unclear") is True and wait:
        log(**trace, waiting="to learn what is meant", found=[])
        wait()
        return []
    if noted:
        noted(plan)
    if background:
        background(lambda: search(root, task, session, plan, files, man, kind, deps, before, repo, trace, start, cost), plan)
        return []
    return search(root, task, session, plan, files, man, kind, deps, before, repo, trace, start, cost)


def search(root, task, session, plan, files, man, kind, deps, before, repo, trace, start, cost):
    """Steps 2 and 3, once triage has decided the task is worth researching."""
    lib = plan.get("library") if isinstance(plan.get("library"), dict) else {}
    name = str(lib.get("name") or "")
    question = " ".join(str(plan.get("landscape") or "").split())[:400]
    out, dropped, finds, wide = [], [], [], None
    with ThreadPoolExecutor(3) as ex:
        needs = "; ".join(map(str, plan.get("needs") or []))
        facts = ex.submit(check_library, name, kind) if name and name not in deps else None
        world = ex.submit(landscape_once, session or f"{root}:{start}", question) if question else None
        code = [f for f in files if os.path.basename(f) not in MANIFESTS and not f.endswith((".md", ".txt"))]
        here = ex.submit(ask, SEARCH % dict(task=task, needs=needs, files=show(files), max=MAX_FINDS), root, "Read,Grep,Glob") if code else None
        for job, what in ((here, "repo search"), (world, "web search")):  # one failing shouldn't lose the other
            try:
                if job is here and here:
                    text, more = here.result()
                    finds = parse(text, "[", "]")[:MAX_FINDS]
                elif job:
                    wide, more = world.result()
                else:
                    continue
                cost += more
            except Exception as e:
                dropped.append(f"{what} failed: {type(e).__name__}: {str(e)[:200]}")
        facts = facts and facts.result()
    now = new_code(root) if repo else ""

    def already(used):  # the agent got there first while we were looking: telling it would only interrupt
        return mentions(now, used) > mentions(before, used)

    if wide:
        out.append(wide)
    elif question:
        dropped.append("web search found nothing it could confirm")
    for find in finds:
        ok, why = check_find(root, find, task)
        if ok and already(ok["rule"].split("/", 1)[1]):
            ok, why = None, f"{find['symbol']}: the agent is already using it"
        out.append(ok) if ok else dropped.append(why)
    if facts and already(name):
        dropped.append(f"{name}: the agent is already using it")
    elif facts:
        out.append(dict(rule=f"library/{name}", ref=man, confidence=0.8,
                        message=f"`{name}` is an established library for this ({lib.get('for', '')}): {facts['version']}, released "
                                f"{facts['released']}, license {facts['license']}. It isn't a dependency yet.",
                        fix="Compare it with writing your own before you start. Writing it yourself is fine if you can say why."))
    elif name and name not in deps:
        dropped.append(f"{name}: not confirmed in the {kind} registry")
    trace.update(cost=round(cost, 5), seconds=round(time.time() - start, 1))
    log(**trace, question=question, found=[f["rule"] for f in out], dropped=dropped)
    return out


agent = Agent("prior-art", events=["task_started", "task_clarified", "file_changed", "context_shared", "consult"], outcomes=False, version="0.4.0",
              description="Finds code and libraries that already do what the agent is about to build.",
              role="You look for existing code, libraries and products that already do what it is about to build, so it can reuse them "
                   "instead of building them again.")


tasks = Tasks()


def notes(found):
    return [Advice.note(f["rule"], note_text(f)) for f in found]


START = "consider" if "--start" in sys.argv and sys.argv[sys.argv.index("--start") + 1:][:1] == ["consider"] else "wait"


def looking_for(plan):
    needs = [str(n) for n in plan.get("needs") or [] if str(n).strip()][:4]
    return "; ".join(needs) or "what this task builds"


def consider_note(plan):
    return Advice.note("look-first", f"Before you build this, look for what already exists: {looking_for(plan)}. Check this repo for code "
                                     "that already does part of it, established libraries, and products or open source projects that do it. "
                                     "Writing your own is fine if you can say why.")


def wait_note(plan):
    how_long = "about a minute" if plan.get("landscape") else "about 20 seconds"
    return Advice.note("researching", f"I'm looking for existing code, libraries and products for this ({looking_for(plan)}). It takes "
                                      f"{how_long}. Call `wait_for_advice` before you start building, so you can weigh what exists first.")


def fresh(found, memory):
    """What this session hasn't heard from prior-art yet, leaving out code the coding agent itself wrote in it."""
    said, wrote = memory.state.setdefault("said", set()), memory.state.setdefault("wrote", set())
    out = [f for f in found if f["rule"] not in said and not (f["rule"].startswith("reuse/") and f.get("ref") in wrote)]
    said.update(f["rule"] for f in out)
    return out


@agent.handle
def review(event, memory):
    if event.type == "file_changed" and event.file:
        memory.state.setdefault("wrote", set()).add(event.file)
    task = tasks.text(event)
    if not task:
        why(f"nothing to research: no task text in a {event.type} event")
        return []
    asked = event.type in ("task_started", "task_clarified")
    start = []

    def background(search, plan):
        if START == "consider":
            start.append(consider_note(plan))
            return
        # Worth a wait only when what exists could change what gets built: a library, or products and projects. Code in the repo,
        # the agent may well find itself, and the search often turns up only what it wrote: promising that would be noise.
        if (plan.get("landscape") or isinstance(plan.get("library"), dict)) and agent.advisor.supports(event.session, "wait_for_advice"):
            start.append(wait_note(plan))
        agent.later(event, lambda: notes(fresh(search(), memory)))

    # A consult waits for its answer (twocents counts a reply to it as one). Anything else is researched in the background,
    # unless this twocents is too old to take advice sent later: then late is better than never.
    later = event.type != "consult" and (START == "consider" or agent.advisor.can_say(event.session))
    done = memory.state.setdefault("researched", [])
    found = research(event.project, task, event.session, wait=(lambda: tasks.wait(event)) if asked else None,
                     background=background if later else None, earlier=list(done),
                     noted=lambda plan: done.append((task, plan.get("needs") or [])))
    return start + notes(fresh(found, memory))


def note_text(f):
    """What a find says to the agent: what exists, how to use it, and where to look, if the message doesn't say."""
    text = f["message"] + (f"\n{f['fix']}" if f.get("fix") else "")
    return text + (f"\nsee: {f['ref']}" if f.get("ref") and f["ref"] not in text else "")


if __name__ == "__main__":
    agent.run()
