"""Checks that don't call a model: python3 -m unittest test_prior_art"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import prior_art as pa

HERE = Path(__file__).parent
SHOP = str(HERE / "evals/fixture")
GOOD = {"file": "src/lib/net.ts", "symbol": "persist", "line": "export async function persist<T>(fn: () => Promise<T>): Promise<T> {",
        "does": "retries", "use": "wrap it", "fit": "exact"}


class Checks(unittest.TestCase):
    def test_real_find_is_kept_with_its_line_number(self):
        ok, _ = pa.check_find(SHOP, GOOD, "call the API")
        self.assertEqual((ok["rule"], ok["ref"]), ("reuse/persist", "src/lib/net.ts"))
        self.assertIn("src/lib/net.ts:4", ok["message"])

    def test_invented_finds_are_dropped(self):
        for change in ({"file": "src/lib/retry.ts"}, {"file": "../../prior_art.py"}, {"file": "/etc/hosts"}, {"file": ""},
                       {"line": "export function persist() {"}, {"line": "persist"}, {"line": ""}, {"symbol": "retry"}, {"symbol": ""}):
            self.assertIsNone(pa.check_find(SHOP, {**GOOD, **change}, "task")[0], change)
        self.assertIsNone(pa.check_find(SHOP, "junk", "task")[0])

    def test_only_a_reference_to_the_symbol_counts_as_naming_it(self):
        for task in ("use persist() here", "use `persist` here", "call net.persist(fn)"):
            self.assertTrue(pa.names_symbol(task, "persist"), task)
        self.assertTrue(pa.names_symbol("rename orderById", "orderById"))
        self.assertFalse(pa.names_symbol("persist the order", "persist"))

    def test_manifests(self):
        self.assertEqual(pa.manifest(SHOP, pa.list_files(SHOP)), ("package.json", "npm", ["fastify", "pg", "zod"]))
        with tempfile.TemporaryDirectory() as d:
            Path(d, "go.mod").write_text("module x\n\nrequire (\n\tgithub.com/a/b v1.2.3\n)\n")
            self.assertEqual(pa.manifest(d, ["go.mod"])[1:], ("go", ["github.com/a/b"]))
            Path(d, "requirements.txt").write_text("requests>=2\nPyYAML==6\n")
            self.assertEqual(pa.manifest(d, ["requirements.txt"])[2], ["requests", "PyYAML"])

    def test_library_names_never_become_other_urls(self):
        with mock.patch.object(pa, "fetch", side_effect=AssertionError("fetched")):
            for name in ("../evil", "a b", "x?y=1", "http://evil.test/x", ""):
                self.assertIsNone(pa.check_library(name, "npm"), name)
                self.assertIsNone(pa.check_library(name, "pypi"), name)

    def test_deprecated_library_is_not_suggested(self):
        info = {"dist-tags": {"latest": "1.0.0"}, "time": {"1.0.0": "2020-01-01T00:00:00Z"}, "versions": {"1.0.0": {"deprecated": "use y"}}}
        with mock.patch.object(pa, "fetch", return_value=info):
            self.assertIsNone(pa.check_library("x", "npm"))


class Background(unittest.TestCase):
    """Triage runs while twocents waits; the search runs after the review has returned, and speaks when done."""

    def setUp(self):
        self.sent = []
        pa.agent.advisor._send = lambda session, method, params: self.sent.append((method.rsplit("/", 1)[1], params)) or True
        pa.agent.advisor._host = {"experimental": {"twocents": {"advice": {}, "status": {}, "outcomes": {}, "wait_for_advice": {}}}}
        pa.tasks = pa.Tasks()
        pa.agent._sessions.clear()
        pa.START = "wait"

    def review(self, type, replies, **kw):
        from twocents_advisor import Event
        replies = [(json.dumps(r), 0.001) for r in replies]
        with mock.patch.object(pa, "ask", side_effect=replies) as ask, mock.patch.object(pa, "check_library", return_value=None):
            out = pa.review(Event(type=type, project=SHOP, session="s", **kw), pa.agent.memory("s"))
            for t in [t for t in __import__("threading").enumerate() if t.daemon and t.is_alive() and t.name.startswith("Thread")]:
                t.join(5)
            return out, ask.call_count

    def test_research_is_sent_later(self):
        out, calls = self.review("task_started", [{"research": True, "needs": ["retry"], "library": {"name": "p-retry", "for": "retry"}}, [GOOD]],
                                 prompt="call the shipping API with retries")
        self.assertEqual(([a.rule for a in out], calls), (["researching"], 2), "the review returns at once; the search ran in the background")
        self.assertIn("wait_for_advice", out[0].text)
        self.assertIn("about 20 seconds", out[0].text, "no web search planned")
        self.assertEqual([m for m, _ in self.sent], ["status", "advice", "status"])
        self.assertEqual(self.sent[1][1]["advice"][0]["rule"], "reuse/persist")
        self.assertEqual([p["working"] for m, p in self.sent if m == "status"], [True, False])

    def test_a_search_of_the_repo_alone_promises_nothing(self):
        out, calls = self.review("task_started", [{"research": True, "needs": ["retry"]}, [GOOD]], prompt="call the shipping API with retries")
        self.assertEqual((out, calls), ([], 2), "what it finds is sent when found, with no wait asked for")
        self.assertEqual([m for m, _ in self.sent], ["status", "advice", "status"])

    def test_nothing_to_research_says_nothing_and_isnt_working(self):
        out, calls = self.review("task_started", [{"research": False}], prompt="rename the order total field")
        self.assertEqual((out, calls, self.sent), ([], 1, []))

    def test_an_unclear_task_waits_for_the_answer_before_returning(self):
        out, _ = self.review("task_started", [{"research": True, "unclear": True}], prompt="build a waiting room for the site")
        self.assertEqual((out, self.sent), ([], []))
        self.assertIn("s", pa.tasks._waiting, "registered before the next event can arrive")

    def test_twocents_0_5_has_no_wait_tool_to_ask_for(self):
        pa.agent.advisor._host = {"experimental": {"twocents": {"advice": {}, "status": {}, "outcomes": {}}}}
        out, _ = self.review("task_started", [{"research": True, "needs": ["retry"]}, [GOOD]], prompt="call the shipping API with retries")
        self.assertEqual(out, [])
        self.assertEqual([m for m, _ in self.sent], ["status", "advice", "status"], "still researched in the background")

    def test_consider_only_tells_the_agent_to_look(self):
        pa.START = "consider"
        out, calls = self.review("task_started", [{"research": True, "needs": ["retry with backoff"]}], prompt="call the shipping API with retries")
        self.assertEqual(([a.rule for a in out], calls, self.sent), (["look-first"], 1, []), "no search, nothing sent later")
        self.assertIn("retry with backoff", out[0].text)

    def test_it_doesnt_repeat_itself_or_point_to_the_agents_own_code(self):
        self.review("task_started", [{"research": True, "needs": ["retry"]}, [GOOD]], prompt="call the shipping API with retries")
        self.sent.clear()
        self.review("task_started", [{"research": True, "needs": ["retry"]}, [GOOD]], prompt="now call the tax API with retries too")
        self.assertEqual([m for m, _ in self.sent], ["status", "status"], "persist was already suggested: nothing new to say")

        pa.agent._sessions.clear()
        self.sent.clear()
        self.review("file_changed", [], file="src/lib/net.ts", diff="+x", added=[])
        self.review("task_started", [{"research": True, "needs": ["retry"]}, [GOOD]], prompt="call the shipping API with retries")
        self.assertEqual([m for m, _ in self.sent], ["status", "status"], "net.ts was written in this session")

    def test_triage_hears_what_this_session_already_researched(self):
        self.review("task_started", [{"research": True, "needs": ["visitor queue"]}, [GOOD]], prompt="we need a waiting room for flash sales")
        replies = [(json.dumps({"research": False}), 0.001)]
        from twocents_advisor import Event
        with mock.patch.object(pa, "ask", side_effect=replies) as ask:
            out = pa.review(Event(type="task_started", project=SHOP, session="s", prompt="build it in the app, we're one instance"), pa.agent.memory("s"))
        self.assertEqual(out, [])
        prompt = ask.call_args[0][0]
        self.assertIn("Already researched earlier in this session", prompt)
        self.assertIn("we need a waiting room for flash sales (looked for: visitor queue)", prompt)

    def test_a_first_task_has_no_earlier_research(self):
        with mock.patch.object(pa, "ask", side_effect=[(json.dumps({"research": False}), 0.001)]) as ask:
            pa.research(SHOP, "add a retry to the shipping API call")
        self.assertNotIn("Already researched", ask.call_args[0][0])

    def test_an_older_twocents_gets_the_research_in_the_reply(self):
        pa.agent.advisor._host = {}  # it didn't say it takes advice sent later
        out, calls = self.review("task_started", [{"research": True, "needs": ["retry"]}, [GOOD]], prompt="call the shipping API with retries")
        self.assertEqual(([a.rule for a in out], calls, self.sent), (["reuse/persist"], 2, []))

    def test_a_consult_is_answered_in_the_reply(self):
        out, _ = self.review("consult", [{"research": True, "needs": ["retry"]}, [GOOD]], question="is there a retry helper for API calls?")
        self.assertEqual([a.rule for a in out], ["reuse/persist"])
        self.assertEqual(self.sent, [])


class Workflow(unittest.TestCase):
    def run_with(self, *replies, task="call the shipping API with retries"):
        replies = [(json.dumps(r) if not isinstance(r, str) else r, 0.001) for r in replies]
        with mock.patch.object(pa, "ask", side_effect=replies) as ask:
            return pa.research(SHOP, task), ask.call_count

    def test_routine_work_stops_after_triage(self):
        self.assertEqual(self.run_with({"research": False}), ([], 1))
        with self.assertRaisesRegex(ValueError, "unreadable reply"):
            self.run_with("sorry, no idea")

    def test_short_messages_cost_nothing(self):
        self.assertEqual(self.run_with(task="yes, do it"), ([], 0))

    def test_folders_outside_git_are_never_searched(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(pa, "ask", return_value=(json.dumps({"research": True, "needs": ["x"]}), 0)) as ask:
            Path(d, "private.txt").write_text("x")
            self.assertEqual(pa.research(d, "call the shipping API with retries"), [])
            self.assertEqual(ask.call_count, 1)
            self.assertNotIn("private.txt", ask.call_args[0][0])

    def test_unknown_library_and_invented_code_are_dropped(self):
        with mock.patch.object(pa, "check_library", return_value=None):
            out, _ = self.run_with({"research": True, "needs": ["retry"], "library": {"name": "nope", "for": "retry"}},
                                   [GOOD, {**GOOD, "file": "made/up.ts"}])
        self.assertEqual([f["rule"] for f in out], ["reuse/persist"])

    def test_says_nothing_about_what_the_agent_already_uses(self):
        for before, after, want in (("", "x = persist(() => call())", []), ("persist(a)", "persist(a)", ["reuse/persist"]),
                                    ("", "persisted = 1", ["reuse/persist"])):
            with mock.patch.object(pa, "new_code", side_effect=[before, after]):
                out, _ = self.run_with({"research": True, "needs": ["retry"]}, [GOOD])
            self.assertEqual([f["rule"] for f in out], want, after)

    def test_new_code_sees_edits_and_new_files(self):
        with tempfile.TemporaryDirectory() as d:
            def git(*a):
                subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@example.com", *a], check=True, capture_output=True)
            git("init", "-q")
            Path(d, "a.ts").write_text("old\n")
            git("add", "."), git("commit", "-qm", "x")
            Path(d, "a.ts").write_text("old\nedited\n")
            Path(d, "b.ts").write_text("created\n")
            self.assertEqual(set(pa.new_code(d).split()), {"edited", "created"})


class Landscape(unittest.TestCase):
    PLAN = json.dumps({"research": True, "needs": ["queue"], "landscape": "What queues exist?"})
    OPTION = {"name": "Q", "kind": "product", "url": "https://example.com/q", "fit": "all of it", "gap": "costs money"}

    def run_with(self, ask, session="", times=1):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(pa, "ask", side_effect=ask) as m, \
                mock.patch.object(pa, "opens", side_effect=lambda u: "dead" not in u):
            return [pa.research(d, "build a secret waiting room for AcmeCo", session) for _ in range(times)], m

    def answer(self, prompt, cwd=None, tools="", timeout=0, model=""):
        if tools != "WebSearch":
            return self.PLAN, 0
        self.assertNotIn("AcmeCo", prompt)
        return json.dumps({"options": [{**self.OPTION, "name": "Gone", "url": "https://dead.example.com"}, self.OPTION]}), 0

    def test_works_in_an_empty_folder_and_drops_dead_links(self):
        (out,), _ = self.run_with(self.answer)
        self.assertEqual([f["ref"] for f in out], ["https://example.com/q"])
        self.assertNotIn("Gone", out[0]["message"])

    def test_unproven_projects_come_last_and_only_one_is_kept(self):
        def stars(url):
            return {"stargazers_count": 9000 if "big" in url else 2, "pushed_at": "2026-01-01T00:00:00Z", "archived": "big" in url}
        options = [{"name": n, "url": f"https://github.com/x/{n}"} for n in ("tiny", "small", "big")]
        with mock.patch.object(pa, "fetch", side_effect=stars), mock.patch.object(pa, "ask", return_value=(json.dumps({"options": options}), 0)):
            found, _ = pa.landscape("q")
        self.assertEqual(found["ref"], "https://github.com/x/big")
        self.assertIn("ARCHIVED", found["message"])
        self.assertIn("tiny (option; 2 stars, last push 2026-01-01, license none stated, unproven)", found["message"])
        self.assertNotIn("small", found["message"])

    def test_searches_once_per_session(self):
        outs, ask = self.run_with(self.answer, "s-once", 2)
        self.assertEqual(outs[0], outs[1])
        self.assertEqual(sum(c.kwargs.get("tools") == "WebSearch" for c in ask.call_args_list), 1)
        self.assertIn("- What queues exist?", ask.call_args_list[-1][0][0])

    def test_a_failed_search_is_not_fatal_and_can_be_retried(self):
        def broken(prompt, cwd=None, tools="", timeout=0, model=""):
            if tools == "WebSearch":
                raise RuntimeError("offline")
            return self.PLAN, 0
        self.assertEqual(self.run_with(broken, "s-retry")[0], [[]])
        self.assertEqual(len(self.run_with(self.answer, "s-retry")[0][0]), 1)

    def test_links_to_private_places_are_never_opened(self):
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=AssertionError("opened")):
            for url in ("http://example.com", "https://127.0.0.1/", "https://localhost/", "https://10.0.0.1/", "https://[::1]/",
                        "https://a:b@example.com/", "https://example.com:8443/", "file:///etc/hosts", ""):
                self.assertFalse(pa.opens(url), url)


class Protocol(unittest.TestCase):
    def test_speaks_mcp_over_stdio(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "review", "arguments": {
                    "event": {"type": "task_started", "project": SHOP, "prompt": "ok"}}}}]
        r = subprocess.run([sys.executable, "-B", str(HERE / "prior_art.py")], input="\n".join(map(json.dumps, msgs)) + "\n",
                           capture_output=True, text=True, timeout=20)
        out = {m["id"]: m["result"] for m in map(json.loads, r.stdout.splitlines())}
        self.assertEqual(out[1]["tools"][0]["inputSchema"]["properties"]["event"]["properties"]["type"]["enum"],
                         ["task_started", "task_clarified", "file_changed", "context_shared", "consult", "reply",
                          "session_changed"])
        self.assertEqual(out[2]["structuredContent"], {"advice": []})


if __name__ == "__main__":
    unittest.main()
