"""Checks that don't call a model: python3 -m unittest test_review"""
import json
import time
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kit  # noqa: E402
import layout  # noqa: E402
import review as rv  # noqa: E402
from twocents_advisor import AddedLine  # noqa: E402

HERE = Path(__file__).parent


class Repo:
    """A throwaway git repo holding the given files."""

    def __init__(self, files):
        tmp = tempfile.TemporaryDirectory()
        unittest.addModuleCleanup(tmp.cleanup)
        self.root = tmp.name
        subprocess.run(["git", "init", "-q", self.root], check=True)
        for f, text in files.items():
            p = Path(self.root, f)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)

    def review(self, file, name="module-boundaries"):
        text = Path(self.root, file).read_text()
        return rv.review_change(name, self.root, file, text, [AddedLine(i, l) for i, l in enumerate(text.splitlines(), 1)])


class Imports(unittest.TestCase):
    def test_javascript(self):
        text = '''// import a from "./comment.js"
import a from "./a.js"; import "./b.js";
import {
  c,
} from './c.js';
export * from "./d.js";
const e = require("./e.js"), f = await import("./f.js");
const s = 'import x from "./string.js"', t = `import y from "./template.js"`;
/* import z from "./block.js" */
const important = from("./not.js");
'''
        self.assertEqual(layout.imports("x.ts", text), [(2, "./a.js"), (2, "./b.js"), (5, "./c.js"), (6, "./d.js"), (7, "./e.js"), (7, "./f.js")])

    def test_go(self):
        text = 'package x\n\nimport "fmt"\nimport y "a.com/y"\nimport (\n\t// "a.com/comment"\n\tz "a.com/z"\n)\n\nvar s = "import"\n'
        self.assertEqual(layout.imports("x.go", text), [(3, "fmt"), (4, "a.com/y"), (7, "a.com/z")])

    def test_python(self):
        text = '"""import a"""\nimport json\nfrom .b import c\nfrom . import d\nfrom e.f import g, h\n'
        self.assertEqual(layout.imports("x.py", text), [(2, "json"), (3, ".b.c"), (4, ".d"), (5, "e.f.g"), (5, "e.f.h")])
        self.assertEqual(layout.imports("x.py", "def broken(:"), [])


class Resolving(unittest.TestCase):
    def test_aliases(self):
        r = Repo({"package.json": '{"name": "top", "imports": {"#x/*": {"types": "./none/*", "default": "./src/*"}}}',
                  "base.json": '{"compilerOptions": {"paths": {"~/*": ["src/*"]}}}',
                  "tsconfig.json": '{"extends": "./base", /* c */ "compilerOptions": {"baseUrl": "src", "paths": {"@one": ["one/index.ts"],}},}',
                  "src/one/index.ts": "", "src/two/a.ts": "", "packages/kit/package.json": '{"name": "@top/kit"}', "packages/kit/z.ts": "", "src/url.ts": "// http://x"})
        res = layout.Resolver(r.root)
        for spec, want in {"@one": "src/one/index.ts", "~/two/a.js": "src/two/a.ts", "#x/two/a.js": "src/two/a.ts", "two/a": "src/two/a.ts",
                           "@top/kit/z.js": "packages/kit/z.ts", "@top/kit": "packages/kit", "react": None, "node:fs": None, "./a.js": "src/two/a.ts",
                           "../one": "src/one", "../three/new.js": "src/three/new.js", "../../../../etc/passwd": None, "./style.css": None}.items():
            self.assertEqual(res.resolve("src/two/b.ts", spec), want, spec)

    def test_python(self):
        res = layout.Resolver(Repo({"app/modules/a/x.py": "", "app/modules/b/y.py": "", "app/modules/a/json.py": ""}).root)
        for spec, want in {"app.modules.b.y.f": "app/modules/b/y.py", "..b.y.f": "app/modules/b/y.py", ".x.f": "app/modules/a/x.py", "json.loads": None, "os.path": None}.items():
            self.assertEqual(res.resolve("app/modules/a/z.py", spec), want, spec)


class Layout(unittest.TestCase):
    def test_a_modules_folder_needs_no_model(self):
        r = Repo({"src/modules/a/x.ts": "", "node_modules/p/modules/q/x.js": ""})
        with mock.patch.object(layout, "ask", side_effect=AssertionError("asked")):
            self.assertEqual(layout.module_parents(r.root), {"src/modules": False})
            self.assertEqual(layout.module_parents(Repo({"src/x.ts": ""}).root), {})

    def test_docs_must_really_say_it(self):
        says = "Each folder in src/features stands alone and must not import another."
        files = {"README.md": says, "src/features/a/x.ts": "", "src/features/b/y.ts": "", "src/only/one/z.ts": ""}
        for parents, want in (([{"dir": "src/features", "quote": says}], {"src/features": False}),
                              ([{"dir": "src/features", "quote": "Features are independent of one another."}], {}),
                              ([{"dir": "src/only", "quote": says}], {}), ([], {})):
            with mock.patch.object(layout, "ask", return_value=(json.dumps({"parents": parents}), 0)) as ask:
                layout._cache.clear()
                root = Repo(files)
                self.assertEqual(layout.module_parents(root.root), want)
                layout.module_parents(root.root)
                self.assertEqual(ask.call_count, 1, "the answer is remembered")

    def test_module_of(self):
        for path, want in {"src/modules/a/x.ts": "src/modules/a", "src/modules/a/b/x.ts": "src/modules/a", "src/modules/x.ts": None, "src/x.ts": None}.items():
            self.assertEqual(layout.module_of(path, {"src/modules": False}), want, path)


class SingleFileModules(unittest.TestCase):
    FILES = {"src/modules/lobby.ts": 'import { send } from "./chat.js";\nimport { x } from "./lobby/rules.js";\nimport "../adapters/redis.js";\n',
             "src/modules/lobby/rules.ts": "", "src/modules/chat.ts": "", "src/modules/index.ts": 'export * from "./lobby.js";\n'}

    def test_a_file_is_a_module_beside_adapters(self):
        r = Repo({**self.FILES, "src/adapters/redis.ts": ""})
        self.assertEqual([(f["rule"], f["evidence"]) for f in r.review("src/modules/lobby.ts")],
                         [("no-cross-module-import", 'import { send } from "./chat.js";'), ("no-outward-import", 'import "../adapters/redis.js";')])
        self.assertEqual(r.review("src/modules/index.ts"), [])

    def test_elsewhere_files_in_a_modules_folder_belong_together(self):
        r = Repo({"nn/modules/conv.py": "from .utils import pair\n", "nn/modules/utils.py": "", "README.md": ""})
        with mock.patch.object(layout, "ask", return_value=('{"parents": []}', 0)):
            self.assertEqual(r.review("nn/modules/conv.py"), [])


class Review(unittest.TestCase):
    def test_only_added_lines_of_code_in_a_module_are_reported(self):
        r = Repo({"src/modules/a/x.ts": 'import "../b/y.js";\nimport "../b/z.js";\n', "src/modules/b/y.ts": "", "src/app.ts": 'import "./modules/b/y.js";\n',
                  "src/modules/a/x.test.ts": 'import "../b/y.js";\n', "src/modules/a/notes.md": 'import "../b/y.js";\n'})
        self.assertEqual([f["evidence"] for f in r.review("src/modules/a/x.ts")], ['import "../b/y.js";', 'import "../b/z.js";'])
        self.assertEqual(len(rv.review_change("module-boundaries", r.root, "src/modules/a/x.ts", "", [AddedLine(2, 'import "../b/z.js";')])), 1)
        for f in ("src/app.ts", "src/modules/a/x.test.ts", "src/modules/a/notes.md"):
            self.assertEqual(r.review(f), [], f)

    def judged(self, read, look=None, name="logic-io"):
        r = Repo({"src/modules/a/x.ts": "const r = load();\nuse(r);\n", "src/modules/a/load.ts": "export const load = () =>\n\tfetch(URL);\n"})
        with mock.patch.object(rv, "ask", side_effect=[(json.dumps(x) if not isinstance(x, str) else x, 0) for x in (read, look) if x is not None]):
            return r.review("src/modules/a/x.ts", name)

    CLAIM = {"rule": "no-io", "line": "const r = load();", "because_file": "src/modules/a/load.ts", "because_line": "fetch(URL);", "message": "load() calls fetch.", "confidence": 0.9}
    ASKED = {"findings": [], "look_up": [{"name": "load", "line": "const r = load();"}]}

    def test_a_claim_about_another_file_needs_proof_there(self):
        (f,) = self.judged(self.ASKED, [self.CLAIM])
        self.assertIn("src/modules/a/load.ts:2", f["message"])
        for change in ({"because_line": "axios(URL);"}, {"because_line": ""}, {"because_file": "src/gone.ts"}, {"because_file": "/etc/hosts"},
                       {"because_file": ""}, {"line": "const r = other();"}, {"line": ""}):
            self.assertEqual(self.judged(self.ASKED, [{**self.CLAIM, **change}]), [], change)

    def test_one_cause_is_one_note_and_doubts_are_dropped(self):
        self.assertEqual(len(self.judged(self.ASKED, [self.CLAIM, {**self.CLAIM, "line": "use(r);"}])), 1)
        self.assertEqual(self.judged(self.ASKED, [{**self.CLAIM, "confidence": 0.75}]), [])
        self.assertEqual(self.judged(self.ASKED, [{**self.CLAIM, "confidence": "high"}]), [])

    def test_the_lookup_decides_lines_that_need_it(self):
        guess = {"findings": [{"rule": "x", "line": "const r = load();", "message": "m", "confidence": 0.9}], "look_up": self.ASKED["look_up"]}
        self.assertEqual(self.judged(guess, [], "unknown-errors"), [])
        self.assertEqual(len(self.judged(guess, [], "logic-io")), 1)

    def test_nothing_to_look_up_means_one_call(self):
        self.assertEqual(self.judged({"findings": [], "look_up": []}), [])
        self.assertEqual(self.judged({"findings": [], "look_up": [{"name": "ghost", "line": "not in the change"}]}), [])

    def test_raw_tabs_are_read_and_garbage_is_an_error(self):
        self.assertEqual(kit.parse('Here:\n```json\n[{"line": "\ts.Put(i)"}]\n```', "[", "]"), [{"line": "\ts.Put(i)"}])
        with self.assertRaisesRegex(ValueError, "unreadable reply"):
            self.judged("I can't help with that")

    def test_every_principle_has_its_text(self):
        for name in ("module-boundaries", *rv.LOOKS):
            self.assertGreater(len(rv.principle(name)), 200)
            self.assertNotIn("paths:", rv.principle(name))
        self.assertEqual(rv.rule_ids("logic-io"), ["no-io", "inject-nondeterminism"])
        self.assertEqual(rv.rule_ids("unknown-errors"), ["no-swallowed-error", "no-guessed-default"])

    def test_a_made_up_rule_id_becomes_a_real_one(self):
        (f,) = self.judged(self.ASKED, [{**self.CLAIM, "rule": "(b)"}])
        self.assertEqual(f["rule"], "no-io")


if __name__ == "__main__":
    unittest.main()


class Burst(unittest.TestCase):
    """Edits that follow each other are reviewed once, on everything they changed."""

    def test_before_undoes_a_diff(self):
        old = "a\nb\nc\nd\ne\nf\ng\nh\n"
        for new in ("a\nB\nc\nd\ne\nf\ng\nh\nI\n", "x\na\nc\nd\ne\nf\ng\nh\n", "", "a\nb\nc\nd\ne\nf\ng\nh\n" + "new\n" * 3, "a\n"):
            diff, _ = rv.change("f.ts", old, new)
            self.assertEqual(rv.before(diff, new), old, new)
        self.assertEqual(rv.before(rv.change("f.ts", "", "one\ntwo\n")[0], "one\ntwo\n"), "")
        self.assertIsNone(rv.before(rv.change("f.ts", old, "a\nB\n")[0], "something else\n"))

    def edit(self, root, file, old, new, session="s"):
        Path(root, file).write_text(new)
        diff, added = rv.change(file, old, new)
        from twocents_advisor import Event
        return Event(type="file_changed", project=root, session=session, file=file, diff=diff, added=added)

    def test_an_edit_during_a_review_is_reviewed_with_it_and_the_older_review_is_dropped(self):
        r = Repo({"m.ts": "const a = 1\n"})
        b = rv.Bursts()
        first = self.edit(r.root, "m.ts", "const a = 1\n", "const a = 1\nconst b = 2\n")
        d1, added1, t1 = b.start(first)
        self.assertEqual((d1, added1), (first.diff, first.added))  # the first edit is reviewed as sent
        second = self.edit(r.root, "m.ts", "const a = 1\nconst b = 2\n", "const a = 1\nconst b = 2\nconst c = 3\n")
        _, added2, t2 = b.start(second)  # arrives while the first is still being reviewed
        self.assertEqual([(a.line, a.text) for a in added2], [(2, "const b = 2"), (3, "const c = 3")])
        self.assertFalse(b.finish(t1))  # the second covers the first's lines
        self.assertTrue(b.finish(t2))
        third = self.edit(r.root, "m.ts", "const a = 1\nconst b = 2\nconst c = 3\n", "const a = 1\nconst b = 2\nconst c = 3\nconst d = 4\n")
        _, added3, t3 = b.start(third)  # the burst is over: a new one starts
        self.assertEqual([a.text for a in added3], ["const d = 4"])
        self.assertTrue(b.finish(t3))

    def test_one_edit_is_reviewed_as_sent(self):
        r = Repo({"m.ts": "x\n"})
        ev = self.edit(r.root, "m.ts", "x\n", "x\ny\n")
        b = rv.Bursts()
        d, added, t = b.start(ev)
        self.assertEqual((d, added), (ev.diff, ev.added))
        self.assertTrue(b.finish(t))

    def test_a_diff_that_no_longer_fits_is_reviewed_as_sent(self):
        r = Repo({"m.ts": "x\n"})
        ev = self.edit(r.root, "m.ts", "x\n", "x\ny\n")
        Path(r.root, "m.ts").write_text("changed again\n")
        b = rv.Bursts()
        d, added, t = b.start(ev)
        self.assertEqual((d, added, t), (ev.diff, ev.added, None))
        self.assertTrue(b.finish(t))


class Plan(unittest.TestCase):
    def setUp(self):
        self.r = Repo({"src/modules/orders/orders.ts": "export const x = 1\n"})

    def plan(self, reply, plan, name="logic-io"):
        with mock.patch.object(rv, "ask", return_value=(json.dumps(reply), 0.001)) as ask:
            return rv.plan_review(name, self.r.root, plan), ask

    def test_a_note_must_quote_the_plan(self):
        plan = "I'll add a discount to orders: the orders module will call fetch('https://rates') to get today's rate."
        good = {"rule": "no-io", "quote": "the orders module will call fetch('https://rates')", "message": "That is IO inside a module.",
                "fix": "Pass a rates port in.", "confidence": 0.9}
        out, ask = self.plan({"notes": [good, dict(good, quote="it will open a database connection")]}, plan)
        self.assertEqual([f["rule"] for f in out], ["plan/no-io"])
        self.assertIn("Your plan says \"the orders module will call fetch('https://rates')\"", out[0]["message"])
        self.assertIn("Modules in this repo: src/modules/orders", ask.call_args[0][0])
        self.assertEqual(rv.advice(out[0]).evidence, "")  # a note: nothing to fix in the code yet

    def test_unsure_and_unknown_rules(self):
        plan = "The orders module will read process.env.RATE directly to get the rate."
        note = {"rule": "made-up", "quote": "read process.env.RATE directly", "message": "m", "confidence": 0.95}
        out, _ = self.plan({"notes": [note]}, plan)
        self.assertEqual(out[0]["rule"], "plan/no-io")  # an id people can turn off
        out, _ = self.plan({"notes": [dict(note, confidence=0.5)]}, plan)
        self.assertEqual(out, [])

    def test_no_modules_no_plan_review_for_module_principles(self):
        r = Repo({"app.ts": "x\n"})
        with mock.patch.object(rv, "ask") as ask:
            self.assertEqual(rv.plan_review("logic-io", r.root, "I will add a fetch call to the app to load the rates table"), [])
            ask.assert_not_called()

    def test_too_short_to_judge(self):
        with mock.patch.object(rv, "ask") as ask:
            self.assertEqual(rv.plan_review("unknown-errors", self.r.root, "doing it now"), [])
            ask.assert_not_called()


class FollowUp(unittest.TestCase):
    def test_not_raised_twice_and_a_moved_problem_is_named(self):
        r = Repo({"src/modules/orders/orders.ts": "const now = Date.now()\n"})
        memory = kit.Memory("s")
        f = dict(rule="inject-nondeterminism", evidence="const now = Date.now()", message="Reads the clock.", fix="")
        file = "src/modules/orders/orders.ts"
        self.assertEqual(len(rv.follow_up([f], file, r.root, memory)), 1)
        self.assertEqual(rv.follow_up([f], file, r.root, memory), [])  # already raised
        Path(r.root, file).write_text("const now = new Date().getTime()\n")
        moved = dict(f, evidence="const now = new Date().getTime()")
        out = rv.follow_up([moved], file, r.root, memory)
        self.assertIn("raised earlier on `const now = Date.now()`", out[0]["message"])
        other = dict(f, rule="no-io", evidence="await fetch(x)")
        self.assertNotIn("raised earlier", rv.follow_up([other], file, r.root, memory)[0]["message"])


class DeclinedSubject(unittest.TestCase):
    def test_a_declined_function_is_not_raised_again_elsewhere(self):
        from twocents_advisor import Outcome
        r = Repo({"src/modules/billing/rates.ts": "export async function todaysRate(c: string) {\n  const res = await fetch(`https://x/${c}`)\n  return res.json()\n}\n",
                  "src/modules/billing/pay.ts": "export async function pay(rate = todaysRate) {\n  return rate('usd')\n}\nexport function other() {\n  return fetch('https://y')\n}\n"})
        memory = kit.Memory("s")
        memory.heard(Outcome(finding="1", rule="no-io", text="", result="declined", evidence="  const res = await fetch(`https://x/${c}`)",
                             reason="todaysRate is injected one level up"), "src/modules/billing/rates.ts")
        f = lambda line, rule="no-io": dict(rule=rule, evidence=line, message="m", fix="")
        out = rv.follow_up([f("export async function pay(rate = todaysRate) {"), f("  return fetch('https://y')"),
                            f("export async function pay(rate = todaysRate) {", "inject-nondeterminism")], "src/modules/billing/pay.ts", r.root, memory)
        self.assertEqual([(o["rule"], o["evidence"]) for o in out], [("no-io", "  return fetch('https://y')"),
                                                                     ("inject-nondeterminism", "export async function pay(rate = todaysRate) {")])

    def test_subject(self):
        r = Repo({"a.ts": "const load = async (id: string) => {\n  await fetch(id)\n}\nclass S {\n  async save(x: T): Promise<void> {\n    if (x) {\n      await db.put(x)\n    }\n  }\n}\n",
                  "a.py": "def handler(event):\n    return requests.get(event.url)\n", "a.go": "func (s *Store) Get(id string) error {\n\treturn s.db.Get(id)\n}\n"})
        self.assertEqual(rv.subject(r.root, "a.ts", "  await fetch(id)"), "load")
        self.assertEqual(rv.subject(r.root, "a.ts", "      await db.put(x)"), "save")
        self.assertEqual(rv.subject(r.root, "a.py", "    return requests.get(event.url)"), "handler")
        self.assertEqual(rv.subject(r.root, "a.go", "\treturn s.db.Get(id)"), "Get")
        self.assertEqual(rv.subject(r.root, "a.go", "not there"), "")
