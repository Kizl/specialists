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


class Workflow(unittest.TestCase):
    def run_with(self, *replies, task="call the shipping API with retries"):
        replies = [(json.dumps(r) if not isinstance(r, str) else r, 0.001) for r in replies]
        with mock.patch.object(pa, "ask", side_effect=replies) as ask:
            return pa.research(SHOP, task), ask.call_count

    def test_routine_work_stops_after_triage(self):
        self.assertEqual(self.run_with({"research": False}), ([], 1))
        self.assertEqual(self.run_with("sorry, no idea"), ([], 1))

    def test_short_messages_cost_nothing(self):
        self.assertEqual(self.run_with(task="yes, do it"), ([], 0))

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


class Protocol(unittest.TestCase):
    def test_speaks_mcp_over_stdio(self):
        msgs = [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "review", "arguments": {
                    "event": {"type": "task_started", "project": SHOP, "prompt": "ok"}}}}]
        r = subprocess.run([sys.executable, "-B", str(HERE / "prior_art.py")], input="\n".join(map(json.dumps, msgs)) + "\n",
                           capture_output=True, text=True, timeout=20)
        out = {m["id"]: m["result"] for m in map(json.loads, r.stdout.splitlines())}
        self.assertEqual(out[1]["tools"][0]["inputSchema"]["properties"]["event"]["properties"]["type"]["enum"],
                         ["task_started", "context_shared", "consult"])
        self.assertEqual(out[2]["structuredContent"], {"advice": []})


if __name__ == "__main__":
    unittest.main()
