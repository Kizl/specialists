"""Checks that don't call a model: python3 -m unittest test_origin"""
import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import origin
import review as rv
from skill_issue_advisor import AddedLine
from test_review import Repo

LOAD = '''export function load(path) {
  try {
    return parseRates(readText(path, "utf8"));
  } catch (e) {
    console.warn("could not load the rates", e);
    return {};
  }
}
'''
OTHER = "export const unrelated = (a, b) => a + b;\n"


def lines(text):
    return [AddedLine(i, l) for i, l in enumerate(text.splitlines(), 1)]


class Origin(unittest.TestCase):
    def repo(self, files, commit=True):
        r = Repo(files)
        if commit:
            self.git(r, "add", "-A")
            self.git(r, "commit", "-qm", "x")
        return r

    def git(self, r, *a):
        subprocess.run(["git", "-C", r.root, "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True)

    def put(self, r, file, text):
        p = Path(r.root, file)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    def test_moved_whichever_comes_first(self):
        for cut in (True, False):
            r = self.repo({"a.js": LOAD + OTHER})
            if cut:
                self.put(r, "a.js", OTHER)
            self.put(r, "b.js", LOAD)
            found, moves = origin.trace(r.root, "b.js", lines(LOAD))
            self.assertEqual([(m.path, m.gone, m.diff) for m in moves], [("a.js", cut, "")])
            self.assertTrue(origin.unchanged(4, lines(LOAD), found))

    def test_moved_and_committed_by_one_command(self):
        r = self.repo({"a.js": LOAD + OTHER})
        self.put(r, "a.js", OTHER), self.put(r, "b.js", LOAD)
        self.git(r, "add", "-A"), self.git(r, "commit", "-qm", "y")
        _, moves = origin.trace(r.root, "b.js", lines(LOAD))
        self.assertEqual([(m.path, m.gone) for m in moves], [("a.js", True)])

    def test_cut_first_and_never_committed(self):
        r = self.repo({"a.js": OTHER}, commit=False)
        cut = "--- a/a.js\n+++ b/a.js\n@@ -1,9 +1,1 @@\n" + "".join("-" + l + "\n" for l in LOAD.splitlines())
        origin.trace(r.root, "a.js", lines(OTHER), cut, "s1")
        self.put(r, "b.js", LOAD)
        self.assertEqual([m.path for m in origin.trace(r.root, "b.js", lines(LOAD), "", "s1")[1]], ["a.js"])
        self.assertEqual(origin.trace(r.root, "b.js", lines(LOAD), "", "s2")[1], [], "another session doesn't know")

    def test_a_catch_that_lost_its_throw_has_changed(self):
        was = LOAD.replace("    return {};\n", "    throw e;\n")
        r = self.repo({"a.js": was})
        self.put(r, "b.js", LOAD)
        found, moves = origin.trace(r.root, "b.js", lines(LOAD))
        self.assertIn("-throw e;", moves[0].diff)
        self.assertFalse(origin.unchanged(4, lines(LOAD), found))
        self.assertTrue(origin.unchanged(3, lines(LOAD), found))

    def test_lost_handling_is_listed_with_the_line_before_it(self):
        was = LOAD.replace("  try {", "  if (!path) {\n    return \"-\";\n  }\n  try {", 1)
        r = self.repo({"a.js": was})
        self.put(r, "b.js", LOAD)
        _, moves = origin.trace(r.root, "b.js", lines(LOAD))
        self.assertEqual(moves[0].lost, [("export function load(path) {", ["if (!path) {", 'return "-";', "}"])])

    def test_a_few_common_lines_are_not_a_move(self):
        r = self.repo({"a.js": "try {\n  go(now);\n} catch (e) {\n  return null;\n}\n"})
        new = "try {\n  stop(now);\n} catch (e) {\n  return null;\n}\n"
        self.put(r, "b.js", new)
        self.assertEqual(origin.trace(r.root, "b.js", lines(new)), ({}, []))

    def test_a_line_only_indented_again_is_old(self):
        r = self.repo({"a.js": "} catch (e) { report(e); }\n"})
        new = "    } catch (e) { report(e); }"
        self.put(r, "a.js", new + "\n")
        found, _ = origin.trace(r.root, "a.js", [AddedLine(1, new)], f"--- a/a.js\n+++ b/a.js\n@@ -1 +1 @@\n-{new.strip()}\n+{new}\n")
        self.assertIn(1, found)


class Policy(unittest.TestCase):
    def judged(self, name, files, after, file, claim, scope="new"):
        r = Repo(files)
        Origin.git(self, r, "add", "-A"), Origin.git(self, r, "commit", "-qm", "x")
        for f, text in after.items():
            Origin.put(self, r, f, text)
        reply = json.dumps({"findings": [{"rule": rv.rule_ids(name)[0], "line": claim, "message": "m", "confidence": 0.9}], "look_up": []})
        with mock.patch.object(rv, "ask", return_value=(reply, 0)) as ask:
            found = rv.review_change(name, r.root, file, after[file], lines(after[file]), scope=scope)
        self.asked = ask.called
        return [f.get("kind", "violation") for f in found]

    def test_an_old_problem_that_moved(self):
        move = dict(files={"a.js": LOAD + OTHER}, after={"a.js": OTHER, "b.js": LOAD}, file="b.js", claim="} catch (e) {")
        self.assertEqual(self.judged("unknown-errors", **move), [])
        self.assertFalse(self.asked, "a pure move costs nothing")
        self.assertEqual(self.judged("unknown-errors", **move, scope="touched"), ["context"])
        self.assertEqual(self.judged("unknown-errors", **{**move, "after": {"b.js": LOAD}}), ["context"], "it may be a copy")

    def test_io_is_judged_by_where_it_ends_up(self):
        for came_from, want in (("src/a.js", ["violation"]), ("src/modules/rates/a.js", [])):
            self.assertEqual(self.judged("logic-io", {came_from: LOAD + OTHER}, {came_from: OTHER, "src/modules/rates/b.js": LOAD}, "src/modules/rates/b.js",
                                         'return parseRates(readText(path, "utf8"));'), want, came_from)


if __name__ == "__main__":
    unittest.main()
