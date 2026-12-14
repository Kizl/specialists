"""python3 -m unittest test_kit"""
import unittest

from unittest import mock

import kit
from kit import Tasks
from skill_issue_advisor import Event


class OnlyAdvises(unittest.TestCase):
    def test_a_model_is_never_given_a_tool_that_changes_things(self):
        with mock.patch.object(kit.subprocess, "run") as run:
            for tools in ("Write", "Edit", "Bash", "Read,Edit", "Read, Grep", "default", "Bash(git *)"):
                with self.assertRaises(ValueError, msg=tools):
                    kit.ask("x", tools=tools)
            run.assert_not_called()


class TasksTest(unittest.TestCase):
    def setUp(self):
        self.tasks = Tasks()

    def send(self, type, wait=False, session="s", **kw):
        event = Event(type=type, session=session, **kw)
        text = self.tasks.text(event)
        if wait:
            self.tasks.wait(event)
        return text

    def test_an_answer_completes_the_task(self):
        self.assertEqual(self.send("task_started", wait=True, prompt="build a waiting room"), "build a waiting room")
        text = self.send("task_clarified", prompt="Q: kind?\nA: lobby")
        self.assertIn("build a waiting room", text)
        self.assertIn("A: lobby", text)
        self.assertEqual(self.send("file_changed", file="a.js", diff="+x"), "", "nothing left to find out")

    def test_an_answer_in_the_next_message(self):
        self.send("task_started", wait=True, prompt="build a waiting room")
        self.assertIn("build a waiting room", self.send("task_started", prompt="a game lobby"))
        self.assertEqual(self.send("task_started", prompt="now fix the tests"), "now fix the tests", "a new task stands by itself")

    def test_if_nobody_asks_the_first_file_tells(self):
        self.send("task_started", wait=True, prompt="build a waiting room")
        text = self.send("file_changed", file="lobby.js", diff="+const players")
        self.assertIn("lobby.js", text)
        self.assertEqual(self.send("file_changed", file="b.js", diff="+x"), "", "only the first")

    def test_edits_usually_say_nothing_and_sessions_are_apart(self):
        self.send("task_started", prompt="add a cache")
        self.assertEqual(self.send("file_changed", file="a.js"), "")
        self.send("task_started", wait=True, prompt="build a tracker")
        self.assertEqual(self.send("file_changed", session="other", file="a.js"), "")

    def test_consult_and_shared_context_pass_through(self):
        self.assertEqual(self.send("consult", question="is there a cache?"), "is there a cache?")
        self.assertEqual(self.send("context_shared", context="using redis"), "using redis")


if __name__ == "__main__":
    unittest.main()
