"""BM25 search over code chunks, tuned for questions about code (identifiers, paths, symbol names)."""
import math
import re
from collections import Counter

from .chunking import Chunk

_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
STOPWORDS = frozenset("""a an the is are was were be been do does did how what where when which who why whom this that these those
of in on at to for from by with about into and or not it its as if then than can could should would will i me my we you your
show tell explain describe find give list please there here code file files function functions class used use uses""".split())


_SUFFIXES = ("ations", "ation", "ings", "ing", "ers", "er", "ed", "es", "s")


def stem(t: str) -> str:
    """Very light stemming so 'calculated' matches calculate() and 'invoices' matches invoice."""
    for suf in _SUFFIXES:
        if t.endswith(suf) and len(t) - len(suf) >= 4:
            t = t[: -len(suf)]
            break
    return t[:-1] if t.endswith("e") and len(t) > 4 else t


_STEMMED_STOP = frozenset(stem(w) for w in STOPWORDS) | STOPWORDS


def tokens(text: str) -> list[str]:
    out = []
    for word in _TOKEN.findall(text):
        spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", word).replace("_", " ")
        out.extend(stem(t) for t in spaced.lower().split() if len(t) > 1)
    return out


def query_terms(question: str) -> list[str]:
    return [t for t in tokens(question) if t not in _STEMMED_STOP]


class Index:
    def __init__(self):
        self.chunks: list[Chunk] = []
        self._tf: list[Counter] = []
        self._df: Counter = Counter()
        self._len: list[int] = []

    def add(self, chunk: Chunk) -> None:
        # path and symbol words count extra: a question about "billing" should find billing.py
        toks = tokens(chunk.text) + tokens(chunk.path) * 3 + tokens(chunk.symbol) * 4
        tf = Counter(toks)
        self.chunks.append(chunk)
        self._tf.append(tf)
        self._len.append(sum(tf.values()))
        self._df.update(tf.keys())

    def __len__(self) -> int:
        return len(self.chunks)

    def search(self, question: str, k: int = 6) -> list[tuple[float, Chunk]]:
        terms = set(query_terms(question))
        if not terms or not self.chunks:
            return []
        n = len(self.chunks)
        avg = sum(self._len) / n
        scored = []
        for tf, length, chunk in zip(self._tf, self._len, self.chunks):
            s = 0.0
            for t in terms:
                f = tf.get(t)
                if f:
                    idf = math.log(1 + (n - self._df[t] + 0.5) / (self._df[t] + 0.5))
                    s += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * length / avg))
            if s > 0:
                scored.append((s, chunk))
        scored.sort(key=lambda x: x[0], reverse=True)
        # at most 2 chunks per file so one big file cannot crowd out the rest
        picked, per_file = [], Counter()
        for s, c in scored:
            if per_file[c.path] < 2:
                picked.append((s, c))
                per_file[c.path] += 1
            if len(picked) == k:
                break
        return picked
