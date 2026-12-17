import unittest

from assistant.chunking import chunk_file
from assistant.redact import is_secret_file, redact
from assistant.search import Index, query_terms, stem


class Chunking(unittest.TestCase):
    def test_python_symbols_get_exact_line_ranges(self):
        src = "import os\n\n\ndef a():\n    return 1\n\n\nclass B:\n    def m(self):\n        pass\n"
        by_symbol = {c.symbol: (c.start, c.end) for c in chunk_file("x.py", src)}
        self.assertEqual(by_symbol["a"], (4, 7))
        self.assertEqual(by_symbol["B"], (8, 8))
        self.assertEqual(by_symbol["m"][0], 9)
        self.assertIn("(module header)", by_symbol)

    def test_markdown_splits_on_headings(self):
        names = [c.symbol for c in chunk_file("R.md", "# Top\ntext\n## Billing\nmore\n")]
        self.assertEqual(names, ["Top", "Billing"])

    def test_unknown_language_falls_back_to_windows_covering_everything(self):
        text = "\n".join(f"line {i}" for i in range(1, 101))
        chunks = chunk_file("data.txt", text)
        self.assertEqual(chunks[0].start, 1)
        self.assertEqual(chunks[-1].end, 100)
        self.assertTrue(all(b.start <= a.end for a, b in zip(chunks, chunks[1:])))   # overlap, no gaps

    def test_huge_function_is_split(self):
        src = "def big():\n" + "\n".join(f"    x{i} = {i}" for i in range(300)) + "\n"
        chunks = chunk_file("big.py", src)
        self.assertGreater(len(chunks), 3)
        self.assertTrue(all(c.end - c.start < 100 for c in chunks))

    def test_empty_file(self):
        self.assertEqual(chunk_file("e.py", ""), [])


class Redaction(unittest.TestCase):
    def test_common_secrets_are_redacted(self):
        text = ("aws = AKIAABCDEFGHIJKLMNOP\n"
                "gh = ghp_abcdefghijklmnopqrstuvwxyz0123456789\n"
                "password = 'hunter2hunter2'\n"
                "auth: Bearer abcdefghijklmnopqrstuvwxyz\n"
                "k = sk-abcdefghijklmnopqrstuvwxyz\n")
        out, n = redact(text)
        self.assertGreaterEqual(n, 5)
        for leaked in ("AKIAABCDEFGHIJKLMNOP", "ghp_abcdef", "hunter2", "abcdefghijklmnopqrstuvwxyz"):
            self.assertNotIn(leaked, out)

    def test_line_count_is_preserved_so_citations_stay_correct(self):
        text = "a\n-----BEGIN RSA PRIVATE KEY-----\nx\ny\n-----END RSA PRIVATE KEY-----\nb"
        out, _ = redact(text)
        self.assertEqual(out.count("\n"), text.count("\n"))
        self.assertEqual(out.splitlines()[-1], "b")

    def test_normal_code_is_untouched(self):
        text = "def get_token_count(tokens):\n    return len(tokens)\n"
        self.assertEqual(redact(text), (text, 0))

    def test_secret_file_names(self):
        for n in (".env", ".env.local", "id_rsa", "server.pem", "cert.KEY", ".npmrc"):
            self.assertTrue(is_secret_file(n), n)
        for n in ("main.py", "environment.md", "keyboard.js"):
            self.assertFalse(is_secret_file(n), n)


class Search(unittest.TestCase):
    def build(self):
        from assistant.chunking import Chunk
        idx = Index()
        idx.add(Chunk("src/billing.py", 1, 3, "def calculate_invoice_total(items): return sum(items)", "calculate_invoice_total"))
        idx.add(Chunk("src/auth.py", 1, 3, "def verify_password(user, password): return True", "verify_password"))
        idx.add(Chunk("README.md", 1, 2, "A tiny shop that sells things", "Demo"))
        return idx

    def test_stemming_matches_inflections(self):
        self.assertEqual(stem("calculated"), stem("calculate"))
        self.assertEqual(stem("invoices"), stem("invoice"))

    def test_question_words_are_dropped(self):
        self.assertEqual(query_terms("Where is the invoice total calculated?"), ["invoic", "total", "calculat"])

    def test_ranking_and_no_match(self):
        idx = self.build()
        self.assertEqual(idx.search("where is the invoice total calculated?")[0][1].path, "src/billing.py")
        self.assertEqual(idx.search("how are passwords verified")[0][1].path, "src/auth.py")
        self.assertEqual(idx.search("kubernetes ingress controller"), [])
        self.assertEqual(idx.search("the of and"), [])      # only stopwords

    def test_at_most_two_chunks_per_file(self):
        from assistant.chunking import Chunk
        idx = Index()
        for i in range(5):
            idx.add(Chunk("big.py", i, i + 1, "invoice total", f"s{i}"))
        self.assertEqual(len(idx.search("invoice total", k=5)), 2)


if __name__ == "__main__":
    unittest.main()
