import http.client
import json
import threading
import unittest

from assistant.server import make_server
from assistant.service import Assistant

from .helpers import make_repo


class ServerCase(unittest.TestCase):
    token = None

    @classmethod
    def setUpClass(cls):
        cls.root = make_repo()
        cls.srv = make_server(Assistant(allowed_roots=[cls.root]), port=0, token=cls.token)
        cls.port = cls.srv.server_address[1]
        cls.t = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def call(self, method, path, body=None, headers=None, raw=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = dict(headers or {})
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        payload = r.read()
        c.close()
        try:
            return r.status, json.loads(payload), r
        except ValueError:
            return r.status, payload, r


class OpenServer(ServerCase):
    def test_health_and_static(self):
        self.assertEqual(self.call("GET", "/health")[0], 200)
        for p in ("/", "/app.js", "/style.css"):
            s, _, r = self.call("GET", p)
            self.assertEqual(s, 200, p)
        csp = r.getheader("Content-Security-Policy")
        self.assertIn("script-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("unsafe-inline", csp)

    def test_security_headers(self):
        _, _, r = self.call("GET", "/health")
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        self.assertTrue(r.getheader("Content-Security-Policy"))
        self.assertEqual(r.getheader("Cache-Control"), "no-store")

    def test_static_whitelist_blocks_traversal(self):
        for p in ("/../README.md", "/%2e%2e/README.md", "/web/index.html", "/assistant/server.py", "/app.js/../server.py"):
            self.assertEqual(self.call("GET", p)[0], 404, p)

    def test_index_ask_snippet_flow(self):
        s, info, _ = self.call("POST", "/api/index", {"path": self.root})
        self.assertEqual(s, 200)
        rid = info["repo_id"]
        s, ans, _ = self.call("POST", "/api/ask", {"repo_id": rid, "question": "Where is the invoice total calculated?"})
        self.assertEqual((s, ans["citations"][0]["path"]), (200, "src/billing.py"))
        s, snip, _ = self.call("GET", f"/api/snippet?repo_id={rid}&path=src/config.py&start=1&end=2")
        self.assertEqual(s, 200)
        self.assertNotIn("AKIAABCDEFGHIJKLMNOP", json.dumps(snip))
        self.assertEqual(self.call("GET", f"/api/overview?repo_id={rid}")[0], 200)

    def test_path_outside_allowed_roots_rejected(self):
        self.assertEqual(self.call("POST", "/api/index", {"path": "/etc"})[0], 400)

    def test_snippet_traversal_and_secret_files(self):
        _, info, _ = self.call("POST", "/api/index", {"path": self.root})
        rid = info["repo_id"]
        for p in ("../../etc/passwd", ".env", "server.pem"):
            self.assertEqual(self.call("GET", f"/api/snippet?repo_id={rid}&path={p}&start=1&end=3")[0], 404, p)

    def test_bad_requests(self):
        self.assertEqual(self.call("POST", "/api/ask", raw=b"{bad", headers={"Content-Type": "application/json"})[0], 400)
        self.assertEqual(self.call("POST", "/api/ask", raw=b"[]", headers={"Content-Type": "application/json"})[0], 400)
        self.assertEqual(self.call("POST", "/api/ask", raw=b"{}", headers={"Content-Type": "text/plain"})[0], 400)
        self.assertEqual(self.call("POST", "/api/ask", {"repo_id": "nope", "question": "x"})[0], 404)
        self.assertEqual(self.call("POST", "/api/nothing", {})[0], 404)
        self.assertEqual(self.call("GET", "/api/nothing")[0], 404)
        self.assertEqual(self.call("POST", "/api/index", {"git_url": "http://github.com/o/r"})[0], 400)

    def test_oversized_body(self):
        s, _, _ = self.call("POST", "/api/ask", raw=b"x" * 70000, headers={"Content-Type": "application/json"})
        self.assertEqual(s, 413)

    def test_errors_do_not_leak_internals(self):
        s, body, _ = self.call("POST", "/api/ask", {"repo_id": "nope", "question": "x"})
        self.assertNotIn("Traceback", json.dumps(body))

    def test_dns_rebinding_host_header_rejected(self):
        s, _, _ = self.call("GET", "/health", headers={"Host": "evil.example"})
        self.assertEqual(s, 403)
        self.assertEqual(self.call("GET", "/health", headers={"Host": f"localhost:{self.port}"})[0], 200)


class TokenServer(ServerCase):
    token = "s3cret-token"

    def test_api_requires_token_but_health_does_not(self):
        self.assertEqual(self.call("GET", "/health")[0], 200)
        self.assertEqual(self.call("GET", "/api/repos")[0], 401)
        self.assertEqual(self.call("POST", "/api/index", {"path": self.root})[0], 401)
        self.assertEqual(self.call("GET", "/api/repos", headers={"Authorization": "Bearer wrong"})[0], 401)
        self.assertEqual(self.call("GET", "/api/repos", headers={"Authorization": "Basic s3cret-token"})[0], 401)
        self.assertEqual(self.call("GET", "/api/repos", headers={"Authorization": "Bearer s3cret-token"})[0], 200)


class MainConfig(unittest.TestCase):
    def test_non_loopback_without_token_is_refused(self):
        import subprocess, sys, os
        env = dict(os.environ, HOST="0.0.0.0", PORT="0")
        env.pop("ASSISTANT_TOKEN", None)
        r = subprocess.run([sys.executable, "-m", "assistant"], env=env, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ASSISTANT_TOKEN", r.stderr + r.stdout)


if __name__ == "__main__":
    unittest.main()
