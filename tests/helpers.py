import os
import tempfile


def make_repo(extra=None):
    """A small repo with code, docs, junk and secrets."""
    d = os.path.realpath(tempfile.mkdtemp(prefix="repo-fixture-"))
    files = {
        "README.md": "# Demo shop\n\nA tiny shop.\n\n## Billing\n\nInvoices are totalled in billing.py.\n",
        "src/billing.py": ("import os\n\n\ndef calculate_invoice_total(items):\n    \"\"\"Sum item prices.\"\"\"\n"
                           "    return sum(i.price for i in items)\n\n\nclass TaxPolicy:\n    def vat_rate(self, country):\n        return 0.2\n"),
        "src/auth.py": "def verify_password(user, password):\n    return hash(password) == user.hash\n\n\ndef issue_session_token(user):\n    return 'abc'\n",
        "src/config.py": "API_KEY = 'AKIAABCDEFGHIJKLMNOP'\nDEBUG = False\n",
        ".env": "SECRET=do-not-index\n",
        "server.pem": "-----BEGIN PRIVATE KEY-----\nzzz\n-----END PRIVATE KEY-----\n",
        "node_modules/junk/index.js": "function calculateInvoiceTotal() {}\n",
        "Dockerfile": "FROM python:3.12\n",
    }
    files.update(extra or {})
    for rel, text in files.items():
        full = os.path.join(d, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(text)
    return d
