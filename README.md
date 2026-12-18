# Repo AI Assistant

[![ci](https://github.com/akshaydhawan85/repo-ai-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/akshaydhawan85/repo-ai-assistant/actions/workflows/ci.yml)

**Ask questions about a codebase and get answers that cite the exact file and line range.**
Point it at a local folder or a public Git URL. It indexes the code, finds the most relevant pieces with BM25 ranking, and then either lists them (offline mode, no API key) or hands them to an LLM that writes the explanation using only those pieces.

- Pure Python **standard library**: no database, no vector store, no build step, nothing to `pip install`.
- Works **offline by default**; an LLM is optional (Anthropic, OpenAI or Amazon Bedrock).
- **Security first**: secrets are redacted before anything is indexed, path traversal and symlink escapes are blocked, the web server is loopback-only by default.
- An original implementation of the common "chat with your repo" pattern. 43 tests.

```bash
python3 -m assistant /path/to/some/repo      # then open http://127.0.0.1:8000
python3 -m unittest discover -s tests -t .   # run the tests
```

---

## Table of contents

1. [Why this exists](#why-this-exists)
2. [How it works](#how-it-works)
3. [Quick start](#quick-start)
4. [Using it from Python](#using-it-from-python)
5. [HTTP API reference](#http-api-reference)
6. [Configuration](#configuration)
7. [Security model](#security-model)
8. [Project layout](#project-layout)
9. [Design decisions](#design-decisions)
10. [Testing](#testing)
11. [Limits and honest caveats](#limits-and-honest-caveats)
12. [Extending it](#extending-it)

---

## Why this exists

New engineers, reviewers and AI agents all ask the same kind of question about unfamiliar code: *where is X handled? what calls Y? how is Z configured?* General chat assistants answer from memory and can invent file names. This assistant answers **only from your code** and shows its evidence, so every claim can be checked in one click.

Design goals:

| Goal | How it is met |
|---|---|
| Answers you can verify | Every answer carries citations of the form `path:start-end`; the UI opens the cited lines. |
| Safe to point at real repositories | Secrets are removed before indexing, `.env`/key files are never read, paths are confined to allowed roots. |
| Useful without an API key | Offline mode returns the ranked, cited excerpts themselves. |
| Easy to audit | ~1,100 lines of standard-library Python, no hidden dependencies. |

---

## How it works

### Architecture

```mermaid
flowchart LR
    subgraph Input
      F["Local folder"]
      G["Public Git URL<br/>https only"]
    end
    F --> S
    G -->|"validated, shallow clone<br/>no hooks, no submodules"| S
    S["Safety checks<br/>allowed roots, symlinks"] --> W["Walk files<br/>skip junk dirs, secret files,<br/>large files, symlinks"]
    W --> R["Redact secrets<br/>line numbers preserved"]
    R --> C["Chunk<br/>functions and classes,<br/>markdown headings,<br/>40-line windows"]
    C --> I[("In-memory BM25 index")]
    Q["Question"] --> T["Query terms<br/>split, stem, drop stopwords"]
    T --> I
    I -->|"top chunks<br/>max 2 per file"| P{"LLM configured?"}
    P -->|no| O["Offline answer:<br/>ranked cited excerpts"]
    P -->|yes| L["LLM answer using only the<br/>excerpts, told they are untrusted"]
    O --> A["Answer + citations"]
    L --> A
    L -.->|"provider error"| O
```

### One question, step by step

```mermaid
sequenceDiagram
    participant U as Browser UI
    participant S as HTTP server
    participant A as Assistant service
    participant X as Index
    participant M as LLM, optional
    U->>S: POST /api/ask repo_id, question, session_id
    S->>S: Host check, token check, JSON and size limits
    S->>A: ask
    A->>X: search with stemmed query terms
    X-->>A: top chunks with path and line range
    alt nothing relevant
        A-->>S: "I couldn't find anything relevant", no model call
    else model configured
        A->>M: numbered excerpts plus question
        M-->>A: answer citing [1], [2]
    else offline
        A-->>S: ranked excerpts
    end
    S-->>U: answer, citations, mode
    U->>S: GET /api/snippet for a clicked citation
    S-->>U: redacted lines, path-confined
```

### Chunking

Good chunk boundaries are what make citations meaningful.

| File type | Strategy |
|---|---|
| Python, JavaScript, TypeScript, Go, Java, Rust, Ruby | One chunk per function, class or method, found with language-aware patterns; a chunk is capped at 80 lines (longer symbols are split). A "(module header)" chunk keeps imports and constants. |
| Markdown | One chunk per heading section. |
| Anything else (YAML, SQL, shell, ...) | Overlapping windows of 40 lines with 5 lines of overlap. |

Each chunk records `path`, `start`, `end` (1-based, inclusive) and the symbol name, so a citation always points at real lines.

### Ranking

BM25 over each chunk, with extra weight where the question is most likely to match:

- the **file path** counts 3x and the **symbol name** counts 4x, so "where is `calculate_invoice_total` defined" finds the definition rather than every caller;
- `camelCase` and `snake_case` identifiers are split into words, and light stemming makes *calculated* match `calculate()` and *invoices* match `invoice`;
- question words ("where", "how", "is the") are dropped as stopwords;
- at most **2 chunks per file** are returned, so one large file cannot crowd out everything else.

### Secret redaction

Redaction runs **before** chunking, so secrets never reach the index, the model prompt, or the browser. It replaces text inside a line, so **line numbers and citations never shift**.

Patterns: private key blocks, AWS access keys, GitHub tokens, `sk-` style API keys, Slack tokens, JWTs, `Bearer` tokens, and assignments such as `password = "..."`, `api_key: ...`, `secret=...`. Files named `.env*`, `id_rsa`, `*.pem`, `*.key`, `*.p12`, `.npmrc`, `.netrc` and similar are **never read at all**.

### Conversation memory

Each browser session keeps its last 6 turns. A short follow-up such as *"and its tests?"* is combined with the previous question before searching. If nothing relevant is found, the assistant says so and **does not call the model**, so it cannot make something up.

---

## Quick start

Requirements: Python 3.10+ (nothing else). `git` is needed only to index a Git URL.

```bash
git clone https://github.com/akshaydhawan85/repo-ai-assistant.git
cd repo-ai-assistant
python3 -m assistant /path/to/a/repo        # indexes the folder, serves the UI on 127.0.0.1:8000
```

Open http://127.0.0.1:8000, type a question such as *"Where is the invoice total calculated?"* and click a citation to see the code.

To index a different repository from the page, paste a folder path (it must be under an allowed root, see [Configuration](#configuration)) or an `https://github.com/owner/repo` URL.

### With a language model (optional)

```bash
export MODEL_PROVIDER=anthropic ANTHROPIC_API_KEY=... ANTHROPIC_MODEL=<model-id>
python3 -m assistant /path/to/repo
```

The page shows *model connected* instead of *offline mode*. If the provider is down, the assistant falls back to offline answers automatically.

### Docker

```bash
docker build -t repo-assistant .
docker run --rm -p 8000:8000 -e ASSISTANT_TOKEN=change-me -v "$PWD:/repos:ro" repo-assistant
```

A non-loopback bind **refuses to start without `ASSISTANT_TOKEN`**.

---

## Using it from Python

```python
from assistant.service import Assistant

a = Assistant(allowed_roots=["/path/to/repos"])
info = a.index_path("/path/to/repos/shop")        # {'repo_id': '...', 'files': 42, 'chunks': 310, ...}
result = a.ask(info["repo_id"], "Where is the invoice total calculated?")

print(result["mode"])            # "offline", "model" or "none" (nothing relevant found)
print(result["answer"])
for c in result["citations"]:    # {'n': 1, 'path': 'src/billing.py', 'start': 4, 'end': 7, 'symbol': 'calculate_invoice_total', 'score': 7.9}
    print(c["n"], c["path"], c["start"], c["end"])

lines = a.snippet(info["repo_id"], "src/billing.py", 1, 20)["lines"]   # redacted, path-confined
```

Plug in a model by passing `llm=make_llm()` (see `assistant/llm.py`) or any callable `(system: str, prompt: str) -> str`.

---

## HTTP API reference

All bodies are JSON. `POST` requires `Content-Type: application/json`. If `ASSISTANT_TOKEN` is set, send `Authorization: Bearer <token>` on every `/api/*` call.

| Method and path | Purpose | Request | Response |
|---|---|---|---|
| `GET /health` | Liveness, no auth | - | `{"status":"ok","repos":1,"mode":"offline"}` |
| `POST /api/index` | Index a folder or Git URL | `{"path": "/repos/shop"}` or `{"git_url": "https://github.com/o/r"}` | `{"repo_id","root","files","lines","chunks","languages","entry_points","redactions","secret_files_skipped"}` |
| `POST /api/ask` | Ask a question | `{"repo_id","question","session_id"}` | `{"answer","mode","citations":[{"n","path","start","end","symbol","score"}]}` |
| `GET /api/snippet?repo_id=&path=&start=&end=` | Show cited lines | query string | `{"path","start","end","lines":[...]}` (max 300 lines, redacted) |
| `GET /api/overview?repo_id=` | Summary of an indexed repo | query string | languages, entry points, top directories, counts |
| `GET /api/repos` | List indexed repos | - | `{"repos":[...]}` |

Error codes: `400` invalid input (message is safe to show), `401` token missing/wrong, `403` unexpected `Host` header, `404` unknown repo or file, `413` body over 64 KB, `500` generic (details are never leaked).

---

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Bind address. Non-loopback requires `ASSISTANT_TOKEN`. |
| `ASSISTANT_ALLOWED_ROOTS` | current directory | Colon-separated folders that may be indexed. |
| `ASSISTANT_TOKEN` | unset | Bearer token required for `/api/*` when set. |
| `ASSISTANT_ALLOWED_HOSTS` | loopback names | Comma-separated `Host` header values accepted (DNS-rebinding defence). |
| `MODEL_PROVIDER` | `offline` | `offline`, `anthropic`, `openai` or `bedrock`. |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | - | Required for `anthropic`. |
| `OPENAI_API_KEY`, `OPENAI_MODEL`, `OPENAI_BASE_URL` | - | For `openai` (and OpenAI-compatible servers). |
| `BEDROCK_MODEL_ID` | - | Required for `bedrock` (uses your AWS credentials). |

Built-in limits (see `indexer.py`, `service.py`): 5,000 files per repo, 200 KB per file, 20 repos and 200 sessions in memory, 12,000 characters of context sent to a model, questions up to 2,000 characters.

---

## Security model

| Threat | Defence |
|---|---|
| Reading files outside the intended folder (`..`, absolute paths, symlinks, sibling-prefix tricks like `/repos-evil`) | Paths are resolved with `realpath` and checked with `commonpath` against allowed roots, for indexing **and** for every snippet request. Symlinks inside a repo are never followed. |
| Secrets leaking to the index, the model or the browser | Redaction before indexing; secret files skipped entirely; snippets are redacted again on the way out. |
| Malicious Git URL (credentials, `file://`, SSH, other hosts, `..` in the path) | Only `https` to github.com, gitlab.com and bitbucket.org, `owner/repo` shape only, no credentials or query strings. Shallow clone with hooks and submodules disabled and a timeout. |
| Prompt injection from text inside the repository | The system prompt states excerpts are untrusted data; the model only receives excerpts, never tools or file access. A hostile README can still influence an answer's wording, so follow the citations. |
| Browser attacks on the local server (DNS rebinding, cross-site POST) | `Host` allow-list, JSON-only POST, strict Content-Security-Policy, UI uses `textContent` only (never `innerHTML`). |
| Resource exhaustion | 64 KB request cap, file and size limits, LRU caps on repos and sessions. |
| Internal error disclosure | Generic `500` responses. |

Redaction is pattern based: it catches common formats, not every possible secret.

---

## Project layout

```text
assistant/
  __main__.py      entry point, reads environment, refuses unsafe binds
  server.py        HTTP server, routing, headers, auth
  service.py       Assistant: index registry, ask, snippet, overview, sessions
  indexer.py       folder walk, limits, redaction, statistics
  chunking.py      language-aware chunking
  search.py        tokenising, stemming, BM25 ranking
  redact.py        secret patterns and secret-file names
  safety.py        allowed-root and Git-URL validation, safe clone
  llm.py           provider selection and the system prompt
  model_gateway.py one interface over Anthropic, OpenAI and Bedrock
web/               index.html, app.js, style.css (no framework)
tests/             unit, service and live-HTTP tests
```

---

## Design decisions

- **BM25, not embeddings.** Code questions are vocabulary-heavy (identifiers, paths), where lexical ranking is strong, fast, explainable and needs no model. Symbol and path weighting recovers most of what embeddings add for code.
- **Citations are the product.** Chunking guarantees line ranges; redaction preserves line counts; the UI opens exactly those lines.
- **Offline first.** A model improves the prose, but the evidence is always available without one.
- **No third-party packages.** Easier to audit, trivial to deploy, nothing to patch.

---

## Testing

```bash
python3 -m unittest discover -s tests -t .
```

43 tests: chunking boundaries and line ranges; redaction patterns and line preservation; ranking and stemming; allowed-roots, symlink and sibling-prefix attacks; Git URL validation; the service with a mocked model (redacted context, fallback on provider errors, follow-ups, no-hit behaviour); and a **live HTTP server** exercising authentication, `400/401/403/404/413`, the static-file whitelist and DNS-rebinding protection.

---

## Limits and honest caveats

- Lexical search only. A question that shares no vocabulary with the code (for example a synonym) can miss.
- Indexes live in memory and are lost on restart.
- Large repositories are capped (see [Configuration](#configuration)).
- Offline mode lists evidence; it does not explain it.
- Not tested against a live model in CI; the model path is covered with a mocked provider.

---

## Extending it

- **New language:** add a pattern to `chunking.py`'s symbol table and a test.
- **Different retriever:** `search.Index` has two methods, `add(chunk)` and `search(query, k)`; swap in embeddings or a hybrid.
- **Another model provider:** `llm.make_llm` returns a callable `(system, prompt) -> str`; return your own.

## Related projects

Part of a small set of reference projects: [ai-assistant-platform](https://github.com/akshaydhawan85/ai-assistant-platform) (wires them together), [multimodal-rag](https://github.com/akshaydhawan85/multimodal-rag), [mcp-gateway](https://github.com/akshaydhawan85/mcp-gateway), [agent-harness](https://github.com/akshaydhawan85/agent-harness).

MIT licensed.
