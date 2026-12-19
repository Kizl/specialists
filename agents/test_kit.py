"""python3 -m unittest test_kit"""
import threading
import unittest

from unittest import mock

import kit
from kit import Agent, Tasks
from twocents_advisor import Advice, Event, Lifecycle, Outcome, Reply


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


class DebugTest(unittest.TestCase):
    def setUp(self):
        self.agent = Agent("a", events=["file_changed"], outcomes=False, replies=False, lifecycle=False)

        @self.agent.handle
        def review(event, memory):
            if event.file == "notes.md":
                kit.why("skipped: notes.md is not code")
            elif event.file == "a.py":
                kit.log(review="a", found=[])
            return []

    def run_review(self, file, debug):
        ev = Event(type="file_changed", session="s", file=file)
        ev.debug = debug
        with mock.patch.object(kit.sys, "stderr"):
            self.agent._review(ev)
        return ev._trace

    def test_why_and_log_go_into_the_trace_only_in_debug_mode(self):
        self.assertEqual(self.run_review("notes.md", True), ["skipped: notes.md is not code"])
        self.assertEqual(self.run_review("a.py", True), ['{"review": "a", "found": []}'])
        self.assertEqual(self.run_review("notes.md", False), [])

    def test_a_quiet_review_says_it_gave_no_reason(self):
        self.assertEqual(self.run_review("b.py", True), ["said nothing, and gave no reason"])

    def test_outside_a_review_why_does_nothing(self):
        kit.why("stray")  # no event under review: must not raise


def changed(change, session="s", reason=""):
    return Event(type="session_changed", session=session, lifecycle=Lifecycle(change=change, reason=reason))


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        self.agent = Agent("a", events=["file_changed"])
        self.log = mock.patch.object(kit, "log")
        self.log.start()
        self.addCleanup(self.log.stop)

    def test_it_subscribes_by_default(self):
        self.assertIn("session_changed", self.agent.advisor.events)
        self.assertNotIn("session_changed", Agent("b", events=["file_changed"], lifecycle=False).advisor.events)

    def test_a_cleared_session_starts_with_an_empty_memory(self):
        self.agent._review(outcome("declined"))
        self.agent._review(changed("resumed", reason="resume"))
        self.assertTrue(self.agent.memory("s").declined(), "a resumed session keeps what it knew")
        self.agent._review(changed("started", reason="clear"))
        self.assertFalse(self.agent.memory("s").declined())

    def test_the_end_of_a_session_it_never_knew_leaves_nothing(self):
        self.assertEqual(self.agent._review(changed("ended", session="ghost")), [])
        self.assertNotIn("ghost", self.agent._sessions)

    def test_ended_sessions_are_dropped_first(self):
        self.agent.MAX_SESSIONS = 3
        for s in ("old", "done", "live"):
            self.agent.memory(s)
        self.agent._review(changed("ended", session="done"))
        self.agent.memory("new")
        self.assertEqual(sorted(self.agent._sessions), ["live", "new", "old"])

    def test_a_resumed_session_is_live_again(self):
        self.agent.memory("s")
        self.agent._review(changed("ended"))
        self.agent._review(changed("resumed"))
        self.assertFalse(self.agent.memory("s").ended)

    def test_it_can_speak_after_compaction(self):
        self.agent.on_session(lambda lc, ev, m: [Advice.note("keep", "still: wiring stays in main.py")] if lc.change == "compacted" else [])
        self.assertEqual(self.agent._review(changed("compacted"))[0].text, "still: wiring stays in main.py")
        self.assertEqual(self.agent._review(changed("resumed")), [])


def reply(message, session="s", rule="layout/astray", evidence=""):
    return Event(type="reply", session=session, file="wiring.py",
                 reply=Reply(finding="f1", rule=rule, text="wiring.py is outside the layout", message=message, evidence=evidence))


class ReplyTest(unittest.TestCase):
    def setUp(self):
        self.agent = Agent("structure", events=["file_changed"], outcomes=False, role="You suggest where code goes.")
        self.prompts = []

    def answer(self, text):
        def fake(prompt, **kw):
            self.prompts.append((prompt, kw))
            return text, 0.001
        return mock.patch.object(kit, "ask", fake), mock.patch.object(kit, "log")

    def test_it_subscribes_to_replies(self):
        self.assertEqual(self.agent.advisor.events, ["file_changed", "reply", "session_changed"])
        self.assertNotIn("reply", Agent("x", events=["file_changed"], replies=False).advisor.events)

    def test_it_answers_a_question(self):
        ask, log = self.answer('{"answer": "Put it in the entry point.", "withdraw": false}')
        with ask, log:
            out = self.agent._review(reply("where should it go then?"))
        self.assertEqual([(a.rule, a.text) for a in out], [("reply/layout/astray", "Put it in the entry point.")])
        prompt = self.prompts[0][0]
        self.assertIn("You are structure", prompt)
        self.assertIn("where should it go then?", prompt)
        self.assertIn("wiring.py is outside the layout", prompt)
        self.assertEqual(self.agent.memory("s").declined(), [])

    def test_a_reasonable_choice_withdraws_the_advice_for_that_session_only(self):
        ask, log = self.answer('{"answer": "", "withdraw": true}')
        with ask, log:
            out = self.agent._review(reply("it only wires modules together, on purpose", evidence=""))
        self.assertIn("won't raise this again", out[0].text)
        self.assertTrue(self.agent.memory("s").turned_down("layout/astray", ""))
        self.assertIn("on purpose", self.agent.memory("s").history())
        self.assertFalse(self.agent.memory("other").turned_down("layout/astray", ""))

    def test_nothing_to_add_sends_nothing(self):
        ask, log = self.answer('{"answer": "", "withdraw": false}')
        with ask, log:
            self.assertEqual(self.agent._review(reply("ok, will move it")), [])

    def test_its_own_context_and_its_own_answer(self):
        self.agent.reply_context(lambda r, ev, m: "modules/bookings, adapters/")
        ask, log = self.answer('{"answer": "fine", "withdraw": false}')
        with ask, log:
            self.agent._review(reply("?"))
        self.assertIn("<context>\nmodules/bookings, adapters/\n</context>", self.prompts[0][0])
        self.agent.on_reply(lambda r, ev, m: [Advice.note("mine", r.message.upper())])
        self.assertEqual(self.agent._review(reply("hi"))[0].text, "HI")


if __name__ == "__main__":
    unittest.main()
