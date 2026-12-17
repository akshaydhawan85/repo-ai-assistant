"""Walk a repository and build a search index. Secrets are redacted before anything is stored."""
import os
from collections import Counter
from dataclasses import dataclass, field

from .chunking import chunk_file
from .redact import is_secret_file, redact
from .search import Index

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".venv-test", "dist", "build", ".next",
             ".terraform", "target", "vendor", ".idea", ".pytest_cache", "coverage", ".mypy_cache"}
TEXT_EXT = {".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".java", ".rs", ".rb", ".md", ".markdown", ".rst", ".txt",
            ".json", ".yaml", ".yml", ".toml", ".sh", ".tf", ".sql", ".html", ".css", ".c", ".h", ".cpp", ".cs", ".kt"}
MAX_FILE_BYTES = 200_000
MAX_FILES = 5_000


@dataclass
class RepoIndex:
    root: str
    index: Index = field(default_factory=Index)
    files: int = 0
    lines: int = 0
    languages: Counter = field(default_factory=Counter)
    redactions: int = 0
    skipped_secret_files: int = 0
    truncated: bool = False
    top_dirs: Counter = field(default_factory=Counter)
    entry_points: list = field(default_factory=list)


ENTRY_NAMES = {"main.py", "app.py", "server.py", "manage.py", "index.js", "main.js", "server.js", "main.go", "main.rs",
               "package.json", "pyproject.toml", "Dockerfile", "docker-compose.yml", "README.md", "Makefile"}


def build_index(root: str) -> RepoIndex:
    repo = RepoIndex(root=root)
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not os.path.islink(os.path.join(dirpath, d)))
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            if os.path.islink(full):
                continue
            if is_secret_file(name):
                repo.skipped_secret_files += 1
                continue
            ext = os.path.splitext(name)[1].lower()
            if ext not in TEXT_EXT:
                continue
            try:
                if os.path.getsize(full) > MAX_FILE_BYTES:
                    continue
                with open(full, encoding="utf-8") as f:
                    text = f.read()
            except (UnicodeDecodeError, OSError):
                continue
            if repo.files >= MAX_FILES:
                repo.truncated = True
                return repo
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            text, n = redact(text)
            repo.redactions += n
            repo.files += 1
            repo.lines += text.count("\n") + 1
            repo.languages[ext] += 1
            if "/" in rel:
                repo.top_dirs[rel.split("/", 1)[0]] += 1
            if name in ENTRY_NAMES and rel.count("/") <= 1:
                repo.entry_points.append(rel)
            for chunk in chunk_file(rel, text):
                repo.index.add(chunk)
    return repo
