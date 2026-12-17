import os
import tempfile
import unittest
from unittest import mock

from assistant import safety
from assistant.llm import SYSTEM_PROMPT, LLMUnavailable, make_llm
from assistant.service import Assistant, NotFound

from .helpers import make_repo


class Safety(unittest.TestCase):
    def test_path_must_be_inside_allowed_roots(self):
        root = make_repo()
        self.assertEqual(safety.resolve_allowed_path(root, [root]), root)
        self.assertEqual(safety.resolve_allowed_path(os.path.join(root, "src"), [root]), os.path.join(root, "src"))
        with self.assertRaises(safety.Rejected):
            safety.resolve_allowed_path("/etc", [root])
        with self.assertRaises(safety.Rejected):
            safety.resolve_allowed_path(os.path.join(root, "src", "..", ".."), [root])

    def test_symlink_escape_is_blocked(self):
        root, outside = make_repo(), tempfile.mkdtemp()
        os.symlink(outside, os.path.join(root, "link"))
        with self.assertRaises(safety.Rejected):
            safety.resolve_allowed_path(os.path.join(root, "link"), [root])

    def test_sibling_prefix_is_not_inside(self):
        root = make_repo()
        sibling = root + "-evil"
        os.makedirs(sibling)
        with self.assertRaises(safety.Rejected):
            safety.resolve_allowed_path(sibling, [root])

    def test_git_url_validation(self):
        ok = safety.validate_git_url("https://github.com/owner/repo.git/")
        self.assertEqual(ok, "https://github.com/owner/repo.git")
        for bad in ("http://github.com/o/r", "git@github.com:o/r.git", "https://user:pw@github.com/o/r",
                    "https://evil.example/o/r", "https://github.com/o/r?x=1", "https://github.com/o", "file:///etc/passwd",
                    "https://github.com/o/r/../../x", "", "ssh://github.com/o/r"):
            with self.assertRaises(safety.Rejected, msg=bad):
                safety.validate_git_url(bad)

    def test_clone_failures_become_rejections(self):
        import subprocess
        with mock.patch("subprocess.run", side_effect=subprocess.CalledProcessError(128, "git")):
            with self.assertRaises(safety.Rejected):
                safety.clone("https://github.com/o/r", "/tmp/x")
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("git", 1)):
            with self.assertRaises(safety.Rejected):
                safety.clone("https://github.com/o/r", "/tmp/x")


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.root = make_repo()
        self.a = Assistant(allowed_roots=[self.root])
        self.info = self.a.index_path(self.root)
        self.rid = self.info["repo_id"]

    def test_index_skips_junk_and_secret_files(self):
        self.assertEqual(self.info["secret_files_skipped"], 2)        # .env and server.pem
        paths = {c.path for c in self.a.repos[self.rid].index.chunks}
        self.assertNotIn("node_modules/junk/index.js", paths)
        self.assertIn("src/billing.py", paths)
        self.assertEqual(self.info["redactions"], 1)
        self.assertIn("src/billing.py", [e for e in paths if e.endswith("billing.py")])

    def test_offline_answer_cites_the_right_code(self):
        r = self.a.ask(self.rid, "Where is the invoice total calculated?")
        self.assertEqual(r["mode"], "offline")
        self.assertEqual(r["citations"][0]["path"], "src/billing.py")
        self.assertEqual(r["citations"][0]["symbol"], "calculate_invoice_total")
        self.assertIn("src/billing.py:", r["answer"])

    def test_no_relevant_code_says_so_and_never_calls_the_model(self):
        calls = []
        a = Assistant(allowed_roots=[self.root], llm=lambda s, p: calls.append(p) or "x")
        rid = a.index_path(self.root)["repo_id"]
        r = a.ask(rid, "kubernetes ingress controller")
        self.assertEqual((r["citations"], r["mode"], calls), ([], "none", []))

    def test_model_gets_redacted_context_and_a_safe_system_prompt(self):
        seen = {}

        def llm(system, prompt):
            seen.update(system=system, prompt=prompt)
            return "Answer [1]"
        a = Assistant(allowed_roots=[self.root], llm=llm)
        rid = a.index_path(self.root)["repo_id"]
        r = a.ask(rid, "what is the API key config value?")
        self.assertEqual((r["mode"], r["answer"]), ("model", "Answer [1]"))
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", seen["prompt"])
        self.assertIn("[REDACTED AWS KEY]", seen["prompt"])
        self.assertIn("untrusted data", seen["system"])
        self.assertIs(seen["system"], SYSTEM_PROMPT)

    def test_model_failure_degrades_to_offline(self):
        def boom(s, p):
            raise RuntimeError("provider down")
        a = Assistant(allowed_roots=[self.root], llm=boom)
        rid = a.index_path(self.root)["repo_id"]
        r = a.ask(rid, "invoice total")
        self.assertEqual(r["mode"], "offline")
        self.assertIn("Model unavailable", r["answer"])
        self.assertTrue(r["citations"])

    def test_short_follow_up_uses_previous_question(self):
        self.a.ask(self.rid, "How is the invoice total calculated?", "s1")
        r = self.a.ask(self.rid, "and the tax?", "s1")
        self.assertTrue(r["citations"])                      # 'tax' alone would be thin; history supplies context

    def test_snippet_is_redacted_and_confined_to_the_repo(self):
        s = self.a.snippet(self.rid, "src/config.py", 1, 2)
        self.assertIn("[REDACTED AWS KEY]", s["lines"][0])
        for bad in ("../../../etc/passwd", "/etc/passwd", ".env", "server.pem", "missing.py"):
            with self.assertRaises(NotFound, msg=bad):
                self.a.snippet(self.rid, bad, 1, 5)
        with self.assertRaises(safety.Rejected):
            self.a.snippet(self.rid, "src/billing.py", 1, 5000)

    def test_unknown_repo_and_empty_question(self):
        with self.assertRaises(NotFound):
            self.a.ask("nope", "hi")
        with self.assertRaises(safety.Rejected):
            self.a.ask(self.rid, "   ")
        with self.assertRaises(safety.Rejected):
            self.a.ask(self.rid, "x" * 2001)

    def test_overview(self):
        o = self.a.overview(self.rid)
        self.assertEqual(o["languages"][".py"], 3)
        self.assertIn("README.md", o["entry_points"])
        self.assertIn("src", o["top_dirs"])

    def test_index_git_uses_validated_url_and_indexes_the_clone(self):
        def fake_clone(url, dest, timeout=120):
            os.makedirs(dest)
            open(os.path.join(dest, "a.py"), "w").write("def hello():\n    return 1\n")
        with mock.patch("assistant.safety.clone", side_effect=fake_clone) as c:
            info = Assistant(allowed_roots=[self.root]).index_git("https://github.com/o/r")
        self.assertEqual(info["files"], 1)
        self.assertEqual(c.call_args[0][0], "https://github.com/o/r")
        with self.assertRaises(safety.Rejected):
            Assistant(allowed_roots=[self.root]).index_git("http://github.com/o/r")


class LlmConfig(unittest.TestCase):
    def test_default_is_offline(self):
        self.assertIsNone(make_llm({}))
        self.assertIsNone(make_llm({"MODEL_PROVIDER": "offline"}))

    def test_missing_key_is_reported(self):
        with self.assertRaises(LLMUnavailable):
            make_llm({"MODEL_PROVIDER": "anthropic"})
        with self.assertRaises(LLMUnavailable):
            make_llm({"MODEL_PROVIDER": "bogus"})

    def test_anthropic_call_goes_through_the_gateway(self):
        sent = []

        def transport(url, headers, body):
            sent.append((url, body))
            return {"content": [{"type": "text", "text": "hello"}], "stop_reason": "end_turn"}
        call = make_llm({"MODEL_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "k", "ANTHROPIC_MODEL": "m"}, transport=transport)
        self.assertEqual(call("be safe", "question"), "hello")
        self.assertEqual(sent[0][1]["system"], "be safe")


if __name__ == "__main__":
    unittest.main()
