"""The assistant: index repositories, answer questions with citations, show cited code."""
import hashlib
import os
import tempfile
from collections import OrderedDict, deque

from . import safety
from .indexer import RepoIndex, build_index
from .llm import SYSTEM_PROMPT
from .redact import is_secret_file, redact
from .search import query_terms

MAX_REPOS = 20
MAX_SESSIONS = 200
CONTEXT_CHARS = 12_000
MAX_SNIPPET_LINES = 300


class NotFound(LookupError):
    pass


class Assistant:
    def __init__(self, allowed_roots=None, workspace=None, llm=None, k=6):
        self.allowed_roots = [os.path.realpath(r) for r in (allowed_roots or [os.getcwd()])]
        self.workspace = os.path.realpath(workspace or tempfile.mkdtemp(prefix="repo-assistant-"))
        self.llm, self.k = llm, k
        self.repos: "OrderedDict[str, RepoIndex]" = OrderedDict()
        self.sessions: "OrderedDict[str, deque]" = OrderedDict()

    # -- indexing ---------------------------------------------------------------------------------
    def _register(self, root: str) -> dict:
        repo_id = hashlib.sha1(root.encode()).hexdigest()[:10]
        self.repos[repo_id] = build_index(root)
        self.repos.move_to_end(repo_id)
        while len(self.repos) > MAX_REPOS:
            self.repos.popitem(last=False)
        return {"repo_id": repo_id, **self.overview(repo_id)}

    def index_path(self, path: str) -> dict:
        return self._register(safety.resolve_allowed_path(path, self.allowed_roots))

    def index_git(self, url: str) -> dict:
        clean = safety.validate_git_url(url)
        dest = tempfile.mkdtemp(dir=self.workspace, prefix="clone-")
        safety.clone(clean, os.path.join(dest, "repo"))
        return self._register(os.path.realpath(os.path.join(dest, "repo")))

    def _repo(self, repo_id: str) -> RepoIndex:
        try:
            return self.repos[repo_id]
        except KeyError:
            raise NotFound("unknown repo_id; index a repository first") from None

    # -- answers ----------------------------------------------------------------------------------
    def ask(self, repo_id: str, question: str, session_id: str = "default") -> dict:
        repo = self._repo(repo_id)
        question = (question or "").strip()
        if not question:
            raise safety.Rejected("a question is required")
        if len(question) > 2000:
            raise safety.Rejected("question is too long")
        history = self.sessions.setdefault(session_id, deque(maxlen=6))
        self.sessions.move_to_end(session_id)
        while len(self.sessions) > MAX_SESSIONS:
            self.sessions.popitem(last=False)

        search_text = question
        if len(query_terms(question)) < 2 and history:       # short follow-up ("and its tests?")
            search_text = history[-1][0] + " " + question
        hits = repo.index.search(search_text, self.k)
        if not hits:
            answer = "I couldn't find anything relevant to that in this repository."
            history.append((question, answer))
            return {"answer": answer, "citations": [], "mode": "none"}

        citations = [{"n": i, "path": c.path, "start": c.start, "end": c.end, "symbol": c.symbol,
                      "score": round(s, 2)} for i, (s, c) in enumerate(hits, 1)]
        mode, note = "offline", ""
        if self.llm:
            try:
                answer = self.llm(SYSTEM_PROMPT, self._prompt(question, hits, history))
                mode = "model"
            except Exception as exc:  # provider down, bad key, budget: degrade, do not fail the request
                answer, note = self._offline_answer(hits), f"\n\n(Model unavailable: {type(exc).__name__}; showing matches only.)"
        else:
            answer = self._offline_answer(hits)
        answer += note
        history.append((question, answer[:500]))
        return {"answer": answer, "citations": citations, "mode": mode}

    @staticmethod
    def _offline_answer(hits) -> str:
        lines = ["Offline mode (no model configured). Most relevant code:"]
        for i, (_, c) in enumerate(hits, 1):
            first = next((l.strip() for l in c.text.splitlines() if l.strip()), "")
            label = f" `{c.symbol}`" if c.symbol and c.symbol != "(module header)" else ""
            lines.append(f"[{i}] {c.ref}{label}: {first[:100]}")
        return "\n".join(lines)

    @staticmethod
    def _prompt(question, hits, history) -> str:
        parts, used = [], 0
        for i, (_, c) in enumerate(hits, 1):
            block = f"[{i}] {c.ref}" + (f" ({c.symbol})" if c.symbol else "") + f"\n{c.text}"
            if used + len(block) > CONTEXT_CHARS:
                break
            parts.append(block)
            used += len(block)
        prior = "".join(f"Earlier question: {q}\nEarlier answer: {a}\n\n" for q, a in list(history)[-2:])
        return f"{prior}EXCERPTS:\n\n" + "\n\n".join(parts) + f"\n\nQUESTION: {question}"

    # -- viewing ----------------------------------------------------------------------------------
    def snippet(self, repo_id: str, path: str, start: int, end: int) -> dict:
        repo = self._repo(repo_id)
        full = os.path.realpath(os.path.join(repo.root, path))
        if os.path.commonpath([full, repo.root]) != repo.root or not os.path.isfile(full) or is_secret_file(os.path.basename(full)):
            raise NotFound("no such file in this repository")
        start, end = max(1, int(start)), int(end)
        if end < start or end - start + 1 > MAX_SNIPPET_LINES:
            raise safety.Rejected(f"choose a range of at most {MAX_SNIPPET_LINES} lines")
        with open(full, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        text, _ = redact("\n".join(lines))
        chosen = text.splitlines()[start - 1:end]
        return {"path": path, "start": start, "end": start + len(chosen) - 1, "lines": chosen}

    def overview(self, repo_id: str) -> dict:
        r = self._repo(repo_id)
        return {"root": os.path.basename(r.root), "files": r.files, "lines": r.lines, "chunks": len(r.index),
                "languages": dict(r.languages.most_common(6)), "top_dirs": dict(r.top_dirs.most_common(8)),
                "entry_points": r.entry_points[:8], "redactions": r.redactions,
                "secret_files_skipped": r.skipped_secret_files, "truncated": r.truncated}
