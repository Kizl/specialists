"""Where the code in an edit came from: written just now, or moved here from somewhere else in the repo.

This only reports facts. What they mean is up to each agent: a hidden error that moved is an old problem, but an import that
moved into a module is a new dependency.

Code counts as moved when a run of the added lines, ignoring indentation, is in the last commit, in another file as it is now, or among the
lines the edits of this session removed. That works whichever comes first, the paste or the cut.
"""
import collections
import difflib
import re
import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path

from layout import CODE, SKIP

MIN = 3  # this much in a row can't be a coincidence: three telling lines, or two long ones
GAP = 4  # runs this close together, in both places, are one move with changes in it
MAX_FILE = 400_000


def norm(line):
    return " ".join(line.split())


def telling(line):
    """Whether a line says something. Braces, `return nil` and the like are everywhere."""
    return len(re.findall(r"\w{2,}", line)) >= 2 and not re.fullmatch(r"(return (nil, )?(err|nil|null|None|false|true);?|if err != nil \{|\}? ?(else|try|finally) ?\{?:?)", norm(line))


def says(line):
    """Whether a line does anything, however short, like `throw e;`. Braces don't, and neither do a file's imports, which differ wherever code goes."""
    return bool(re.search(r"\w{2,}", line)) and not re.match(r'\s*(import\b|from\s.*\bimport\b|package\s|(?!return\b)([\w.]+ )?"[^"]*"$)', line)


def weight(line):
    return 0 if not telling(line) else 1.5 if len(re.findall(r"\w+", line)) >= 5 else 1


def indent(line):
    s = line.expandtabs(4)
    return len(s) - len(s.lstrip())


@dataclass
class Source:
    path: str
    lines: list
    gone: bool  # the code is no longer there: a finished move, not a copy or the first half of one


@dataclass
class Line:
    """An added line that was already in the repo."""
    source: Source
    at: int   # its index in source.lines
    run: tuple  # (first, last) added line numbers of the unbroken run it is part of


@dataclass
class Move:
    """Code that came from one place, perhaps with changes."""
    path: str
    original: list  # the whole file it came from
    gone: bool
    first: int  # added line numbers
    last: int
    diff: str  # what changed on the way, "" if nothing did
    lost: list  # the lines of the original that aren't here, each with the line before it that is


_removed, _lock = {}, threading.Lock()  # session -> the lines its edits removed, by file


def remember(session, file, diff):
    """Keep what an edit removed. Code cut before it is pasted, and never committed, is nowhere else."""
    gone, hunk = [], []
    for l in diff.splitlines() + ["@@"]:
        if l.startswith("-") and not l.startswith("---"):
            hunk.append(l[1:])
        elif hunk:
            gone.append(hunk)
            hunk = []
    with _lock:
        if len(_removed) > 50 and session not in _removed:
            _removed.pop(next(iter(_removed)))
        kept = _removed.setdefault(session, collections.deque(maxlen=200))
        kept.extend((file, h) for h in gone)
        return list(kept)


def git(root, *a):
    r = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", root, *a], capture_output=True, text=True, errors="replace")
    return r.stdout if r.returncode == 0 else None


def sources(root, file, removed, wanted):
    """Every place code could have come from, likeliest first."""
    now = Path(root, file).read_text(errors="replace") if Path(root, file).is_file() else ""
    base = "HEAD"
    if git(root, "show", f"HEAD:{file}") == now:  # this edit is already committed, so look at what was there before
        base = "HEAD~1"
    changed = {f for f in (git(root, "diff", "--name-only", "--no-renames", base) or "").splitlines() if f.endswith(CODE) and not SKIP.search(f)}
    out = []
    for f in [file, *sorted(changed - {file})][:60]:
        old = git(root, "show", f"{base}:{f}")
        if old and len(old) < MAX_FILE:
            p = Path(root, f)
            here = {norm(l) for l in p.read_text(errors="replace").splitlines()} if p.is_file() and f != file else set()
            out.append((f, old.splitlines(), here))
    for f, lines in removed:
        p = Path(root, f)
        here = {norm(l) for l in p.read_text(errors="replace").splitlines()} if p.is_file() and f != file else set()
        out.append((f, lines, here))
    # Everything else is as it was. git finds the files that share a line with the edit, so that a large repo isn't read in full.
    shared = git(root, "grep", "-lFI", "--untracked", *[x for w in sorted(wanted, key=len, reverse=True)[:40] for x in ("-e", w)]) or ""
    for f in [f for f in shared.splitlines() if f != file and f not in changed and f.endswith(CODE) and not SKIP.search(f)][:30]:
        p = Path(root, f)
        if p.is_file() and p.stat().st_size < MAX_FILE:
            out.append((f, p.read_text(errors="replace").splitlines(), None))
    return out


def whole(lines, first, last):
    """A part of a file, widened to the functions it starts and ends in."""
    while last > first and not lines[last].strip():
        last -= 1
    for _ in range(6):
        if first and indent(lines[first]) and lines[first].strip():
            first -= 1
    for _ in range(15):
        if last + 1 < len(lines) and (indent(lines[last]) or not lines[last].strip() or indent(lines[last + 1])):
            last += 1
    return lines[first:last + 1]


def lost(diff, left, here):
    """(a kept line, [the lines after it that are missing]) for each gap in a move. Lines that are elsewhere in the edit, or stayed behind, aren't missing."""
    out, last, gap = [], "", []
    for l in diff + [" "]:
        if l.startswith("-"):
            gap.append(l[1:])
        elif l.startswith("+") or not l.strip():
            continue
        else:
            last = l[1:]
        if l.startswith("-") and len(gap) == 1:
            out.append((last, gap))
        elif not l.startswith("-"):
            gap = []
    return [(a, g) for a, g in out if any(says(l) and l not in left and l not in here for l in g)]


def trace(root, file, added, diff="", session=""):
    """({line number: Line}, [Move]) for the added lines that were already in the repo."""
    removed = remember(session, file, diff)
    nums, text = [a.line for a in added], [norm(a.text) for a in added]
    wanted = {t for t in text if telling(t)}
    if not wanted:
        return {}, []
    index, places = collections.defaultdict(list), []
    for f, lines, here in sources(root, file, removed, {a.text.strip() for a in added if telling(a.text)}):
        ns = [norm(l) for l in lines]
        if not wanted.intersection(ns):
            continue
        places.append((f, lines, ns, here))
        for j, l in enumerate(ns):
            if l in wanted and len(index[l]) < 60:
                index[l].append((len(places) - 1, j))
    runs, i = [], 0
    while i < len(text):
        best = None
        for s, j in index.get(text[i], []):
            ns, a, b = places[s][2], 0, 1
            while i - a > 0 and j - a > 0 and text[i - a - 1] == ns[j - a - 1] and nums[i - a] == nums[i - a - 1] + 1 and (not runs or runs[-1][1] < i - a - 1):
                a += 1
            while i + b < len(text) and j + b < len(ns) and text[i + b] == ns[j + b] and nums[i + b] == nums[i + b - 1] + 1:
                b += 1
            size = sum(weight(t) for t in text[i - a:i + b])
            if not best or size > best[0]:
                best = (size, i - a, i + b - 1, s, j - a)
        if best:
            runs.append(best[1:] + (best[0],))
            i = best[2] + 1
        else:
            i += 1
    # Join runs from the same place with small changes between them.
    groups = []
    for r in runs:
        g = groups[-1] if groups else None
        if g and g[-1][2] == r[2] and 0 < r[0] - g[-1][1] <= GAP + 1 and 0 < r[3] - (g[-1][3] + g[-1][1] - g[-1][0]) <= 3 * GAP:
            g.append(r)
        else:
            groups.append([r])
    # A line this edit only re-indented or put back is the same line, however short the run.
    same_edit = {norm(l[1:]) for l in diff.splitlines() if l.startswith("-") and not l.startswith("---")}
    lines, moves = {}, []
    for g in groups:
        f, original, ns, here = places[g[0][2]]
        real = sum(r[4] for r in g) >= MIN
        if not real and not (f == file and all(text[k] in same_edit for r in g for k in range(r[0], r[1] + 1) if telling(text[k]))):
            continue
        told = [ns[r[3] + k] for r in g for k in range(r[1] - r[0] + 1) if telling(ns[r[3] + k])]
        gone = f == file or here is not None and sum(t in here for t in told) <= len(told) / 2
        src = Source(f, original, gone)
        for r in g:
            for k in range(r[1] - r[0] + 1):
                lines[nums[r[0] + k]] = Line(src, r[3] + k, (nums[r[0]], nums[r[1]]))
        if real:
            was = whole(original, g[0][3], g[-1][3] + g[-1][1] - g[-1][0])
            now = whole([a.text for a in added], g[0][0], g[-1][1])
            left = {norm(l) for l in original} & here if here else set()  # not lost: it stayed behind
            d = [l for l in difflib.unified_diff([norm(l) for l in was], [norm(l) for l in now], lineterm="", n=2)][2:]
            real_change = any(l[0] in "+-" and says(l[1:]) and l[1:] not in left for l in d)
            moves.append(Move(f, original, gone, nums[g[0][0]], nums[g[-1][1]], "\n".join(d) if real_change else "", lost(d, left, set(text)) if real_change else []))
    return lines, moves


def unchanged(line, added, lines):
    """Whether an added line was moved together with all that decides what it means: the block it opens, and what comes right after. A `catch` that
    moved without its `throw`, or a call that moved without its error check, has changed."""
    me = lines.get(line)
    if not me:
        return False
    text = {a.line: a.text for a in added}
    end, n = line, line + 1
    while n in text and (not text[n].strip() or indent(text[n]) > indent(text[line])):
        n += 1
    while n in text and not text[n].strip():
        n += 1
    end = n if n in text and indent(text[n]) >= indent(text[line]) else n - 1
    while end > line and not text.get(end, "").strip():
        end -= 1
    if end <= me.run[1]:
        return True
    # The run may stop at the end of the function, where the code around it is naturally different.
    return indent(text.get(end, "")) == 0 and end - 1 <= me.run[1] and end != line + 1
