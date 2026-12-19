"""Checks that don't call a model: python3 -m unittest test_structure"""
import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import structure

LOBBY = {"applies": True, "unclear": False, "modules": [{"name": "Lobby", "decides": "who is in", "needs": ["a store"]}],
         "adapters": [{"name": "redis_rooms", "does": "saves rooms"}], "entry": "starts it", "trap": "counting in Lua"}


class StructureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.waited = tmp.name, []
        subprocess.run(["git", "init", "-q", self.root], check=True)

    def plan(self, reply, task="build a lobby for a game"):
        with mock.patch.object(structure, "ask", return_value=(json.dumps(reply), 0)) as ask, contextlib.redirect_stderr(io.StringIO()):
            found = structure.plan(self.root, task, lambda: self.waited.append(1))
        self.asked = ask.called
        return found

    def test_a_plan_names_folders(self):
        message, fix = self.plan(LOBBY)
        for part in ("modules/lobby: who is in. Passed in: a store.", "adapters/redis-rooms: saves rooms.", "Watch for: counting in Lua."):
            self.assertIn(part, message)
        self.assertIn("If the user asked for something else, do that", fix)

    def with_code(self):
        for i in range(structure.NEW + 1):
            Path(self.root, f"f{i}.py").write_text("limit = 10  # cents\n")

    def split(self, scope, reply=None, task="split f0.py up, it does too much"):
        self.with_code()
        answers = [(json.dumps(scope), 0), (json.dumps(reply), 0)]
        with mock.patch.object(structure, "ask", side_effect=answers) as ask, contextlib.redirect_stderr(io.StringIO()):
            found = structure.plan(self.root, task)
        self.calls = ask.call_count
        return found

    def test_a_split_of_existing_code(self):
        reply = {"parts": [{"path": "rules.py", "holds": "the limit", "io": False}, {"path": "store.py", "holds": "files", "io": True}, {"path": "../out.py", "holds": "x"}],
                 "order": ["move the limit"], "keep": [{"file": "f0.py", "line": "limit = 10  # cents", "why": "w"}, {"file": "f0.py", "line": "made_up = 1", "why": "w"},
                                                      {"file": "../../etc/passwd", "line": "root:x:0", "why": "w"}]}
        message, fix = self.split({"reorganise": True, "into": ["f0.py", "made/up.py"], "target": ["f0.py"]}, reply)
        self.assertIn("store.py (does IO): files.", message)
        self.assertIn("f0.py:1: `limit = 10 # cents`", message)
        for wrong in ("out.py", "made_up", "passwd"):
            self.assertNotIn(wrong, message)
        self.assertIn("don't fix them as part of the move", fix)

    def test_no_split_when_decided_or_when_the_target_is_made_up(self):
        self.assertIsNone(self.split({"reorganise": True, "into": ["rules.py"], "target": ["f0.py"]}, task="split the limit out of f0.py into rules.py"))
        self.assertEqual(self.calls, 1)
        for scope in ({"reorganise": False, "target": ["f0.py"]}, {"reorganise": True, "target": ["nope.py"]}):
            self.assertIsNone(self.split(scope))
            self.assertEqual(self.calls, 1)

    def test_projects_with_code_are_left_alone(self):
        self.with_code()
        self.assertIsNone(self.plan(LOBBY))
        self.assertFalse(self.asked)

    def test_outside_git_nothing_is_read(self):
        with tempfile.TemporaryDirectory() as d:
            self.root = d
            self.assertIsNone(self.plan(LOBBY))
            self.assertFalse(self.asked)

    def test_technical_names_are_not_modules(self):
        for name in ("shared", "redis", "services", "Utils", ""):
            self.assertIsNone(self.plan({**LOBBY, "modules": [{"name": name}]}), name)

    def test_waits_when_unclear_and_is_silent_when_it_does_not_apply(self):
        self.assertIsNone(self.plan({**LOBBY, "unclear": True}))
        self.assertEqual(self.waited, [1])
        self.assertIsNone(self.plan({**LOBBY, "applies": False}))
        self.assertEqual(self.waited, [1])


if __name__ == "__main__":
    unittest.main()


class Watching(unittest.TestCase):
    """After its advice, it keeps an eye on the edits, in code."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        subprocess.run(["git", "init", "-q", self.root], check=True)
        structure.agent._sessions.clear()

    def event(self, kind, **kw):
        from twocents_advisor import Event
        return Event(type=kind, project=self.root, session="s", **kw)

    def created(self, file, text="x = 1\n"):
        p = Path(self.root, file)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return self.event("file_changed", file=file, diff=f"--- a/{file}\n+++ b/{file}\n@@ -0,0 +1 @@\n+{text.strip()}\n")

    def run_events(self, *events, reply=None):
        out = []
        with mock.patch.object(structure, "ask", side_effect=reply or []), contextlib.redirect_stderr(io.StringIO()):
            for ev in events:
                out.append([a.rule for a in structure.agent._review(ev)])
        return out

    def test_the_first_file_outside_the_layout_gets_one_note(self):
        got = self.run_events(self.event("task_started", prompt="build a lobby for a game"), reply=[(json.dumps(LOBBY), 0)])
        for f in ("src/modules/lobby/lobby.ts", "src/index.ts", "src/lobby.test.ts", "src/rules.ts", "src/more.ts"):
            got += self.run_events(self.created(f))
        self.assertEqual(got, [["layout"], [], [], [], ["layout/astray"], []])

    def test_a_declined_layout_is_not_watched(self):
        from twocents_advisor import Outcome
        got = self.run_events(self.event("task_started", prompt="build a lobby for a game"), reply=[(json.dumps(LOBBY), 0)])
        declined = self.event("finding_outcome", outcome=Outcome(finding="f", rule="layout", text="...", result="declined",
                                                                  reason="the user wants one flat file"))
        got += self.run_events(declined, self.created("src/rules.ts"))
        self.assertEqual(got, [["layout"], [], []])

    def test_no_layout_no_watching(self):
        got = self.run_events(self.event("task_started", prompt="build a lobby for a game"), reply=[(json.dumps({**LOBBY, "applies": False}), 0)])
        got += self.run_events(self.created("src/rules.ts"))
        self.assertEqual(got, [[], []])

    def test_a_line_to_keep_that_is_gone_gets_a_note_once(self):
        for i in range(structure.NEW + 1):
            Path(self.root, f"f{i}.py").write_text("x = 1\n")
        Path(self.root, "f0.py").write_text("if not lock.acquire(): raise Busy()\nx = 1\n")
        scope = {"reorganise": True, "target": ["f0.py"]}
        reply = {"parts": [{"path": "a.py", "holds": "rules"}, {"path": "b.py", "holds": "io", "io": True}],
                 "keep": [{"file": "f0.py", "line": "if not lock.acquire(): raise Busy()", "why": "two writers at once"}]}
        got = self.run_events(self.event("task_started", prompt="split f0.py up, it does too much"), reply=[(json.dumps(scope), 0), (json.dumps(reply), 0)])
        moved = self.created("a.py", "if not lock.acquire(): raise Busy()\n")
        Path(self.root, "f0.py").write_text("x = 1\n")
        edit = self.event("file_changed", file="f0.py", diff="--- a/f0.py\n+++ b/f0.py\n@@ -1,2 +1 @@\n-if not lock.acquire(): raise Busy()\n x = 1\n")
        got += self.run_events(moved, edit)  # still in a.py: nothing to say
        Path(self.root, "a.py").write_text("pass\n")
        got += self.run_events(edit, edit)
        self.assertEqual(got, [["layout"], [], [], ["split/lost"], []])
