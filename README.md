# Repo AI Assistant

Ask questions about a codebase and get answers that **cite the exact files and line ranges**. Point it at a local folder or a public Git URL; it indexes the code, retrieves the relevant chunks with BM25, and either lists them (offline mode, no API key) or hands them to an LLM to write the answer.

Pure Python standard library. No database, no vector store, no build step. This is an original implementation of the common "chat with your repo" pattern.

```
python3 -m assistant            # then open http://127.0.0.1:8000
python3 -m unittest discover -s tests -t .
```

## How it works

```
 folder / git URL ──► safety checks ──► walk (skip junk, symlinks, secret files)
                                           │
                                  redact secrets, then chunk
                              (functions/classes, md headings, windows)
                                           │
 question ──► query terms (stemmed) ──► BM25 (path×3, symbol×4) ──► top chunks
                                           │
                      offline: cited list   │   model: excerpts as untrusted data
                                           ▼
                         answer + citations [path:start-end]
```

| Piece | File | What it does |
|---|---|---|
| Chunking | `assistant/chunking.py` | Symbol-aware for py/js/ts/go/java/rs/rb, heading-aware for Markdown, overlapping windows otherwise. Exact line ranges, so citations are real. |
| Redaction | `assistant/redact.py` | Strips private keys, AWS/GitHub/OpenAI/Slack tokens, JWTs, Bearer tokens and `password=` style assignments **before indexing**. Line counts are preserved. `.env`, `*.pem`, `id_rsa` etc. are never read. |
| Search | `assistant/search.py` | BM25 with identifier splitting (`camelCase`, `snake_case`), light stemming and stopwords, max 2 chunks per file. |
| Safety | `assistant/safety.py` | Allowed-roots check on resolved paths (blocks `..`, symlink escapes, sibling-prefix tricks). Git URLs: https only, no credentials, github/gitlab/bitbucket, `owner/repo` shape. Shallow clone with hooks and submodules off. |
| LLM | `assistant/llm.py`, `model_gateway.py` | Optional. Anthropic, OpenAI or Bedrock behind one interface. Errors fall back to offline answers. |
| Service | `assistant/service.py` | Index registry, short per-session memory for follow-ups, "I couldn't find anything" instead of guessing when nothing matches. |
| Server + UI | `assistant/server.py`, `web/` | Loopback by default, Host-header check, JSON-only POST, 64 KB cap, optional bearer token, strict CSP. The UI only ever uses `textContent`. |

## Configuration

See `.env.example`. By default the assistant runs **offline** and needs nothing. For model-written answers set `MODEL_PROVIDER` and the matching key/model variables.

`ASSISTANT_ALLOWED_ROOTS` limits which local folders can be indexed (default: the current directory). Binding to anything other than loopback refuses to start without `ASSISTANT_TOKEN`.

```
docker build -t repo-assistant .
docker run --rm -p 8000:8000 -e ASSISTANT_TOKEN=change-me -v "$PWD:/repos:ro" repo-assistant
```

## Security notes

- Repository content is treated as **untrusted**: the system prompt tells the model to ignore instructions found inside excerpts, and secrets are removed before they can reach an index, a prompt or the browser.
- A model can still be influenced by hostile text in a repo. Treat answers as leads and follow the citations.
- Redaction is pattern-based. It catches common formats, not every possible secret.

## Limits

- Lexical search only (no embeddings), so a question that shares no vocabulary with the code can miss. Query stemming and symbol weighting reduce this.
- Indexes live in memory; restarting clears them.
- Large repos are capped by file count and size (see `indexer.py`).
- Offline mode lists evidence rather than writing an explanation.

## Tests

43 tests cover chunking, redaction, ranking, path and URL safety, the service with a mocked model, and a live HTTP server (auth, 400/401/403/404/413, static whitelist, DNS-rebinding Host check).

MIT licensed.
