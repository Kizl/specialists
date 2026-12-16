"""python3 -m unittest test_kit"""
import threading
import unittest

from unittest import mock

import kit
from kit import Agent, Tasks
from twocents_advisor import Advice, Event, Outcome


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


def outcome(result, rule="r", evidence="x = 1", reason="", file="a.py", session="s"):
    return Event(type="finding_outcome", session=session, file=file,
                 outcome=Outcome(finding="f1", rule=rule, text="t", result=result, evidence=evidence, reason=reason))


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.agent = Agent("a", events=["file_changed"])
        self.seen = []

        @self.agent.handle
        def review(event, memory):
            self.seen.append(memory.history())
            return [Advice.note("n", "hi")]

    def test_it_hears_outcomes_without_being_asked_to(self):
        self.assertIn("finding_outcome", self.agent.advisor.events)
        self.assertEqual(self.agent._review(outcome("declined", reason="the user wants it")), [])
        self.assertEqual(len(self.agent._review(Event(type="file_changed", session="s"))), 1)
        self.assertIn('"the user wants it"', self.seen[0])
        self.assertIn("`r` on `x = 1` in a.py", self.seen[0])

    def test_only_declines_are_history_and_sessions_are_apart(self):
        self.agent._review(outcome("fixed"))
        self.agent._review(outcome("ignored"))
        self.agent._review(outcome("declined", session="other"))
        self.agent._review(Event(type="file_changed", session="s"))
        self.assertEqual(self.seen, [""])
        self.assertTrue(self.agent.memory("other").turned_down("r", "  x =   1 "))
        self.assertFalse(self.agent.memory("other").turned_down("other-rule", "x = 1"))

    def test_a_reason_it_cant_see(self):
        self.agent._review(outcome("declined"))
        self.assertIn("no reason you can see", self.agent.memory("s").history())

    def test_it_can_reply_to_an_outcome(self):
        self.agent.on_outcome(lambda o, ev, m: [Advice.note("ack", f"ok, {o.result}")])
        self.assertEqual(self.agent._review(outcome("declined"))[0].text, "ok, declined")

    def test_later_says_it_is_working_then_speaks(self):
        sent, gate = [], threading.Event()
        self.agent.advisor._send = lambda session, method, params: sent.append((method.rsplit("/", 1)[1], params)) or True
        t = self.agent.later(Event(type="file_changed", session="s"), lambda: (gate.wait(5), [Advice.note("late", "found it")])[1])
        self.assertEqual(sent, [("status", {"session": "s", "working": True})])
        gate.set()
        t.join(5)
        self.assertEqual([m for m, _ in sent], ["status", "advice", "status"])
        self.assertEqual(sent[1][1]["advice"][0]["text"], "found it")
        self.assertFalse(sent[2][1]["working"])

    def test_a_failed_background_job_still_says_it_stopped(self):
        sent = []
        self.agent.advisor._send = lambda session, method, params: sent.append(params) or True
        with mock.patch.object(kit, "log"):
            self.agent.later(Event(type="file_changed", session="s"), lambda: 1 / 0).join(5)
        self.assertEqual([p.get("working") for p in sent], [True, False])

    def test_memory_is_bounded(self):
        self.agent.MAX_SESSIONS = 3
        for i in range(5):
            self.agent.memory(str(i))
        self.assertEqual(list(self.agent._sessions), ["2", "3", "4"])


if __name__ == "__main__":
    unittest.main()
