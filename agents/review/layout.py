"""Which module a file belongs to, and which files it imports. All of it is read from the repo; the one model call
only finds where the repo's own docs describe its modules, and code checks the quote."""
import ast
import json
import posixpath
import re
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kit import ask, list_files, log, parse  # noqa: E402

DOCS = ("README.md", "AGENTS.md", "CLAUDE.md", "ARCHITECTURE.md", "CONTRIBUTING.md", "docs/architecture.md", "docs/ARCHITECTURE.md")
JS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
CODE = JS + (".py", ".go")
SKIP = re.compile(r"(^|/)(node_modules|dist|build|vendor|\.venv|venv)/")

ASK_DOCS = """Below are a repository's own docs and its folders. Some repos are organised into modules (or features, domains, contexts, plugins):
sibling folders of business code that must not depend on each other. Find whether these docs SAY so.

%(docs)s

Folders:
%(dirs)s

Reply with ONLY this JSON: {"parents": [{"dir": "<folder whose direct subfolders are the modules>", "quote": "<the sentence, copied exactly,
that says those folders must be independent of each other>"}]}
Use {"parents": []} unless a sentence in the docs says it. A folder that merely looks like modules does not count."""


def clean(text):
    return " ".join(text.split())


_cache, _lock = {}, threading.Lock()


def module_parents(root):
    """{folder: flat} for folders that hold modules: any folder named `modules`, or one the repo's docs describe that way.
    A repo that has never said it's organised in modules isn't held to it.

    A module is a subfolder. When flat, a single file is one too. That needs an `adapters` or `integration` folder next to it: plenty
    of repos have a `modules` folder full of files that belong together."""
    files = [f for f in list_files(root) if f.endswith(CODE)]
    dirs = {posixpath.dirname(f) for f in files}
    all_dirs = {d[:m.start()] for d in dirs for m in re.finditer(r"/|$", d)}
    named = {}
    for d in dirs:
        if m := re.match(r"((?:.*/)?modules)(/|$)", d):
            flat = any(posixpath.join(posixpath.dirname(m[1]), beside) in all_dirs for beside in ("adapters", "integration"))
            if m[2] or flat:
                named[m[1]] = flat
    if named:
        return named
    docs = {d: p.read_text(errors="replace")[:12_000] for d in DOCS for p in [Path(root, d)] if p.is_file()}
    if not docs or not files:
        return {}
    key = (str(root), hash(json.dumps(docs)), hash(tuple(sorted(dirs))))
    with _lock:
        if key in _cache:
            return _cache[key]
        shown = sorted({"/".join(d.split("/")[:4]) for d in dirs if d})[:200]
        text, cost = ask(ASK_DOCS % dict(docs="\n\n".join(f"<file path=\"{d}\">\n{t}\n</file>" for d, t in docs.items()), dirs="\n".join(shown)))
        found, everything = {}, clean(" ".join(docs.values()))
        for p in parse(text, "{", "}").get("parents") or []:
            d, quote = str(p.get("dir") or "").strip("/ "), clean(str(p.get("quote") or ""))
            if len(quote) > 20 and quote in everything and len({x[len(d) + 1:].split("/")[0] for x in dirs if x.startswith(d + "/")}) > 1:
                found[d] = False
        log(layout=sorted(found), cost=cost)
        _cache[key] = found
        return found


def module_of(path, parents):
    """The module a repo-relative path is in, as its folder or its file without the extension, or None."""
    for p in sorted(parents, key=len, reverse=True):
        rest = path[len(p) + 1:] if path.startswith(p + "/") else ""
        if "/" in rest:
            return f"{p}/{rest.split('/')[0]}"
        name = rest.split(".")[0]
        if parents[p] and rest.endswith(CODE) and name not in ("index", "__init__", "mod", "main", "doc"):
            return f"{p}/{name}"
    return None


# --- imports -----------------------------------------------------------------

# Comments and strings are matched too, so that an import inside one is stepped over.
JS_TOKEN = re.compile(r"""//[^\n]*|/\*.*?\*/
    |(?<![\w.$])(?:import|export)\b[^;'"`()]*?\bfrom\s*(?P<q1>['"])(?P<a>[^'"\n]+)(?P=q1)
    |(?<![\w.$])import\s*(?P<q2>['"])(?P<b>[^'"\n]+)(?P=q2)
    |(?<![\w.$])(?:import|require)\s*\(\s*(?P<q3>['"])(?P<c>[^'"\n]+)(?P=q3)
    |"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`""", re.S | re.X)
GO_TOKEN = re.compile(r"""//[^\n]*|/\*.*?\*/|^import\s*\((?P<block>.*?)^\)|^import\s+(?:[\w.]+\s+)?"(?P<one>[^"\n]+)"|"(?:\\.|[^"\\\n])*"|`[^`]*`""", re.S | re.M)


def imports(path, text):
    """(line number, what is imported) for each import in a file."""
    def line(i):
        return text.count("\n", 0, i) + 1
    if path.endswith(JS):
        return [(line(m.start(g)), m[g]) for m in JS_TOKEN.finditer(text) for g in "abc" if m[g]]
    if path.endswith(".go"):
        out = []
        for m in GO_TOKEN.finditer(text):
            if m["one"]:
                out.append((line(m.start("one")), m["one"]))
            elif m["block"]:
                block = re.sub(r"//[^\n]*", lambda c: " " * len(c[0]), m["block"])
                out += [(line(m.start("block") + s.start(1)), s[1]) for s in re.finditer(r'"([^"\n]+)"', block)]
        return out
    if path.endswith(".py"):
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            return []
        out = []
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                out += [(n.lineno, a.name) for a in n.names]
            elif isinstance(n, ast.ImportFrom):
                base = "." * n.level + (n.module or "")
                # `from app.modules import accounts` names the module last.
                out += [(n.lineno, base + ("" if base.endswith(".") else ".") + a.name) for a in n.names if a.name != "*"] or [(n.lineno, base)]
        return out
    return []


def jsonc(path):
    """A JSON file that may have comments and trailing commas, as tsconfig does."""
    try:
        text = Path(path).read_text(errors="replace")
        text = re.sub(r'("(?:\\.|[^"\\\n])*")|//[^\n]*|/\*.*?\*/', lambda m: m[1] or "", text, flags=re.S)
        d = json.loads(re.sub(r'("(?:\\.|[^"\\\n])*")|,(?=\s*[}\]])', lambda m: m[1] or "", text))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def above(path):
    """The folders over a file, nearest first, ending with the root ("")."""
    d = posixpath.dirname(path)
    while d:
        yield d
        d = posixpath.dirname(d)
    yield ""


def strings(v):
    """Every path in a package.json import target, which may be nested by condition."""
    return [v] if isinstance(v, str) else [s for x in (v.values() if isinstance(v, dict) else v if isinstance(v, list) else []) for s in strings(x)]


class Resolver:
    """Turns what an import says into the repo path it means, or None for packages and the standard library."""

    def __init__(self, root):
        self.root = Path(root)
        self.files = set(list_files(root))
        self.dirs = {d for f in self.files for d in above(f)}
        self.packages = {}  # workspace package name -> folder
        for f in self.files:
            if posixpath.basename(f) == "package.json" and not SKIP.search(f):
                name = jsonc(self.root / f).get("name")
                if isinstance(name, str):
                    self.packages[name] = posixpath.dirname(f)

    def real(self, path):
        """The file or folder in the repo a path without its final form refers to."""
        path = posixpath.normpath(path)
        if path.startswith("..") or path.startswith("/"):
            return None
        stem = re.sub(r"\.(m|c)?jsx?$", "", path)
        for c in [path] + [s + e for s in (path, stem) for e in JS + (".py",)]:
            if c in self.files:
                return c
        return next((d for d in (path, stem) if d in self.dirs and d != "."), None)

    def resolve(self, path, spec):
        found = (self.js if path.endswith(JS) else self.go if path.endswith(".go") else self.py)(path, spec)
        return found if found and not SKIP.search(found) else None

    def patterns(self, table, base, spec):
        for pat, targets in table.items():
            pre, star, post = pat.partition("*")
            if spec == pat or star and spec.startswith(pre) and spec.endswith(post) and len(spec) >= len(pre) + len(post):
                mid = spec[len(pre):len(spec) - len(post)] if star else ""
                for t in strings(targets):
                    if found := self.real(posixpath.join(base, t.replace("*", mid))):
                        return found
        return None

    def js(self, path, spec):
        if spec.startswith("."):
            if found := self.real(posixpath.join(posixpath.dirname(path), spec)):
                return found
            # Not written yet: the path still says which module it will be in.
            to = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
            return None if to.startswith("..") else to if to.endswith(JS) else None if posixpath.splitext(to)[1] else to + ".ts"
        for d in above(path):
            if spec.startswith("#") and posixpath.join(d, "package.json") in self.files:
                return self.patterns(jsonc(self.root / d / "package.json").get("imports") or {}, d, spec)
        for d in above(path):
            config = next((c for c in ("tsconfig.json", "jsconfig.json") if posixpath.join(d, c) in self.files), None)
            if config:
                if found := self.tsconfig(posixpath.join(d, config), spec):
                    return found
                break
        for name, d in self.packages.items():
            if spec == name or spec.startswith(name + "/"):
                return self.real(posixpath.join(d, spec[len(name) + 1:])) or d or None
        return None

    def tsconfig(self, file, spec, depth=0):
        c, here = jsonc(self.root / file), posixpath.dirname(file)
        options = c.get("compilerOptions") or {}
        base = posixpath.join(here, options.get("baseUrl") or ".")
        found = self.patterns(options.get("paths") or {}, base, spec)
        if not found and options.get("baseUrl"):
            found = self.real(posixpath.join(base, spec))
        parent = c.get("extends")
        if not found and isinstance(parent, str) and parent.startswith(".") and depth < 5:
            parent = posixpath.normpath(posixpath.join(here, parent))
            found = self.tsconfig(parent if parent.endswith(".json") else parent + ".json", spec, depth + 1)
        return found

    def go(self, path, spec):
        for d in above(path):
            mod = posixpath.join(d, "go.mod")
            if mod in self.files:
                m = re.search(r"^module\s+(\S+)", (self.root / mod).read_text(errors="replace"), re.M)
                if m and (spec == m[1] or spec.startswith(m[1] + "/")):
                    return self.real(posixpath.join(d, spec[len(m[1]) + 1:]))
                return None
        return None

    def py(self, path, spec):
        dots = len(spec) - len(spec.lstrip("."))
        parts = [p for p in spec.split(".") if p]
        if dots:
            bases = [posixpath.normpath(posixpath.join(posixpath.dirname(path), "../" * (dots - 1) or "."))]
        else:
            bases = list(above(path))[::-1]
            bases = ["", "src"] + [b for b in bases if b not in ("", "src")]
        for base in bases:
            for n in range(len(parts), 0, -1):  # the last name may be a function, not a file
                if found := self.real(posixpath.join(base, *parts[:n])):
                    # A bare top-level name that only matches a neighbour is more likely a package of that name.
                    return None if not dots and n == 1 and len(parts) > 1 and base not in ("", "src") else found
        return None
