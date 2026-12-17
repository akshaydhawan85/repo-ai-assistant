"""python -m assistant [path-to-repo]   (configure with environment variables, see README)"""
import os
import sys

from .llm import LLMUnavailable, make_llm
from .server import make_server
from .service import Assistant


def main():
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8000"))
    roots = [r for r in os.environ.get("ASSISTANT_ALLOWED_ROOTS", "").split(os.pathsep) if r] or [os.getcwd()]
    initial = sys.argv[1] if len(sys.argv) > 1 else None
    if initial:
        roots.append(os.path.abspath(initial))
    try:
        llm = make_llm()
    except LLMUnavailable as exc:
        print(f"Model not available ({exc}); running offline.", file=sys.stderr)
        llm = None
    assistant = Assistant(allowed_roots=roots, llm=llm)
    if initial:
        info = assistant.index_path(initial)
        print(f"Indexed {info['files']} files ({info['chunks']} chunks) from {initial}; repo_id={info['repo_id']}")
    token = os.environ.get("ASSISTANT_TOKEN") or None
    if host not in ("127.0.0.1", "localhost", "::1") and not token:
        sys.exit("Refusing to listen on a non-loopback address without ASSISTANT_TOKEN set.")
    server = make_server(assistant, host, port, token, os.environ.get("ASSISTANT_ALLOWED_HOSTS", "").split(",") if os.environ.get("ASSISTANT_ALLOWED_HOSTS") else None)
    print(f"Repo AI Assistant on http://{host}:{port}  ({'model' if llm else 'offline'} mode)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
