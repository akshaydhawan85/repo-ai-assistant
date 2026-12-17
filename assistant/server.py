"""HTTP server: a small JSON API plus the static web UI. Standard library only.

Safe by default: binds to loopback, rejects unexpected Host headers (DNS rebinding), requires JSON bodies on POST
(blocks cross-site form posts), caps request size, sends a strict Content-Security-Policy, and can require a bearer
token for the API (ASSISTANT_TOKEN).
"""
import hmac
import json
import os
import pathlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .safety import Rejected
from .service import Assistant, NotFound

WEB = pathlib.Path(__file__).resolve().parent.parent / "web"
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8")}
MAX_BODY = 64 * 1024
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; base-uri 'none'; "
       "form-action 'none'; frame-ancestors 'none'")


def make_server(assistant: Assistant, host="127.0.0.1", port=8000, token=None, allowed_hosts=None):
    loopback = host in ("127.0.0.1", "localhost", "::1")
    hosts = set(allowed_hosts or ([] if not loopback else ["localhost", "127.0.0.1", "[::1]"]))

    class Handler(BaseHTTPRequestHandler):
        server_version = "RepoAssistant"

        # ---- helpers
        def _send(self, code, body, ctype="application/json", extra=None):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _err(self, code, msg):
            self._send(code, {"error": msg})

        def _host_ok(self):
            if not hosts:
                return True
            h = self.headers.get("Host", "").lower()
            if h.startswith("["):                      # IPv6 literal, e.g. [::1]:8000
                name = h.split("]")[0] + "]"
            else:
                name = h.rsplit(":", 1)[0] if ":" in h else h
            return name in hosts

        def _authorized(self):
            if not token:
                return True
            given = self.headers.get("Authorization", "")
            return given.startswith("Bearer ") and hmac.compare_digest(given[7:].encode(), token.encode())

        def _json_body(self):
            if "application/json" not in self.headers.get("Content-Type", ""):
                raise Rejected("Content-Type must be application/json")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise OverflowError
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                raise Rejected("invalid JSON") from None
            if not isinstance(body, dict):
                raise Rejected("JSON object expected")
            return body

        # ---- routes
        def do_GET(self):
            if not self._host_ok():
                return self._err(403, "host not allowed")
            u = urlparse(self.path)
            if u.path in STATIC:
                name, ctype = STATIC[u.path]
                return self._send(200, (WEB / name).read_bytes(), ctype)
            if u.path == "/health":
                return self._send(200, {"status": "ok", "repos": len(assistant.repos),
                                        "mode": "model" if assistant.llm else "offline"})
            if not u.path.startswith("/api/"):
                return self._err(404, "not found")
            if not self._authorized():
                return self._err(401, "token required")
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            try:
                if u.path == "/api/overview":
                    return self._send(200, assistant.overview(q.get("repo_id", "")))
                if u.path == "/api/snippet":
                    return self._send(200, assistant.snippet(q.get("repo_id", ""), q.get("path", ""),
                                                              int(q.get("start", 1)), int(q.get("end", 40))))
                if u.path == "/api/repos":
                    return self._send(200, {"repos": [{"repo_id": k, **assistant.overview(k)} for k in assistant.repos]})
            except NotFound as e:
                return self._err(404, str(e))
            except (Rejected, ValueError) as e:
                return self._err(400, str(e))
            self._err(404, "not found")

        def do_POST(self):
            if not self._host_ok():
                return self._err(403, "host not allowed")
            if not self.path.startswith("/api/"):
                return self._err(404, "not found")
            if not self._authorized():
                return self._err(401, "token required")
            try:
                body = self._json_body()
                if self.path == "/api/index":
                    if body.get("git_url"):
                        return self._send(200, assistant.index_git(str(body["git_url"])))
                    return self._send(200, assistant.index_path(str(body.get("path", ""))))
                if self.path == "/api/ask":
                    return self._send(200, assistant.ask(str(body.get("repo_id", "")), str(body.get("question", "")),
                                                         str(body.get("session_id", "default"))[:64]))
                self._err(404, "not found")
            except OverflowError:
                self._err(413, "request too large")
            except NotFound as e:
                self._err(404, str(e))
            except Rejected as e:
                self._err(400, str(e))
            except Exception:  # never leak internals
                self._err(500, "internal error")

        def log_message(self, *a):
            pass

    return ThreadingHTTPServer((host, port), Handler)
