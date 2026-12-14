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

    def test_projects_with_code_are_left_alone(self):
        for i in range(structure.NEW + 1):
            Path(self.root, f"f{i}.py").write_text("x = 1\n")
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
