"""Split source files into chunks that follow code structure (functions, classes, headings).

Each chunk remembers its file, 1-based inclusive line range and the symbol it belongs to, so every answer can
cite `path:start-end`.
"""
import re
from dataclasses import dataclass

MAX_CHUNK_LINES = 80
WINDOW = 40
OVERLAP = 5

_SYMBOL_PATTERNS = {
    ".py": re.compile(r"^ {0,4}(?:async\s+def|def|class)\s+(\w+)"),
    ".js": re.compile(r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:function\*?|class)\s+(\w+)|^(?:export\s+)?const\s+(\w+)\s*=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*=>"),
    ".go": re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)|^type\s+(\w+)\s+(?:struct|interface)"),
    ".java": re.compile(r"^\s{0,4}(?:public|private|protected)\s+(?:static\s+)?(?:final\s+)?[\w<>\[\],\s]+?\s+(\w+)\s*\("),
    ".rs": re.compile(r"^\s{0,4}(?:pub\s+)?(?:async\s+)?(?:fn|struct|enum|trait|impl)\s+(\w+)"),
    ".rb": re.compile(r"^\s{0,4}(?:def|class|module)\s+(\w+)"),
}
_SYMBOL_PATTERNS[".ts"] = _SYMBOL_PATTERNS[".tsx"] = _SYMBOL_PATTERNS[".jsx"] = _SYMBOL_PATTERNS[".js"]
_HEADING = re.compile(r"^(#{1,3})\s+(.+?)\s*$")


@dataclass
class Chunk:
    path: str
    start: int
    end: int
    text: str
    symbol: str = ""

    @property
    def ref(self) -> str:
        return f"{self.path}:{self.start}-{self.end}"


def _windows(path, lines, first, last, symbol=""):
    """Fixed windows over lines[first:last] (0-based, last exclusive)."""
    out, i = [], first
    while i < last:
        j = min(i + WINDOW, last)
        text = "\n".join(lines[i:j])
        if text.strip():
            out.append(Chunk(path, i + 1, j, text, symbol))
        if j >= last:
            break
        i = j - OVERLAP
    return out


def _split_at(path, lines, bounds, ext_symbols):
    """bounds: sorted [(line_index, symbol)]. Chunk = from one boundary up to the next."""
    out = []
    if bounds[0][0] > 0:
        out += _windows(path, lines, 0, bounds[0][0], "(module header)")
    for k, (start, sym) in enumerate(bounds):
        end = bounds[k + 1][0] if k + 1 < len(bounds) else len(lines)
        if end - start > MAX_CHUNK_LINES:
            out += _windows(path, lines, start, end, sym)
        else:
            text = "\n".join(lines[start:end])
            if text.strip():
                out.append(Chunk(path, start + 1, end, text, sym))
    return out


def chunk_file(path: str, text: str) -> list[Chunk]:
    lines = text.splitlines()
    if not lines:
        return []
    ext = "." + path.rsplit(".", 1)[-1].lower() if "." in path.rsplit("/", 1)[-1] else ""
    if ext in (".md", ".markdown", ".rst"):
        bounds = [(i, m.group(2)) for i, l in enumerate(lines) if (m := _HEADING.match(l))]
        if bounds:
            return _split_at(path, lines, bounds, True)
    pat = _SYMBOL_PATTERNS.get(ext)
    if pat:
        bounds = []
        for i, line in enumerate(lines):
            m = pat.match(line)
            if m:
                name = next((g for g in m.groups() if g), "")
                bounds.append((i, name))
        if bounds:
            return _split_at(path, lines, bounds, True)
    return _windows(path, lines, 0, len(lines))
