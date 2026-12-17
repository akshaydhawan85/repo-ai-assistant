"""Guards for the two risky inputs: local paths and git URLs."""
import os
import re
import subprocess
from urllib.parse import urlparse

ALLOWED_GIT_HOSTS = {"github.com", "gitlab.com", "bitbucket.org"}
_REPO_PATH = re.compile(r"^/[\w.-]+/[\w.-]+?(?:\.git)?/?$")


class Rejected(ValueError):
    """The input was refused; the message is safe to show to the user."""


def resolve_allowed_path(path: str, allowed_roots: list[str]) -> str:
    """Return the real path if it is inside one of the allowed roots (symlinks resolved), else raise."""
    if not path or "\x00" in path:
        raise Rejected("a folder path is required")
    real = os.path.realpath(os.path.expanduser(path))
    if not os.path.isdir(real):
        raise Rejected("not a folder")
    for root in allowed_roots:
        root = os.path.realpath(root)
        if real == root or os.path.commonpath([real, root]) == root:
            return real
    raise Rejected("that folder is outside the allowed roots (set ASSISTANT_ALLOWED_ROOTS)")


def validate_git_url(url: str, hosts=ALLOWED_GIT_HOSTS) -> str:
    u = urlparse((url or "").strip())
    if u.scheme != "https":
        raise Rejected("only https git URLs are accepted")
    if u.username or u.password or u.query or u.fragment:
        raise Rejected("URLs with credentials or query strings are not accepted")
    if (u.hostname or "").lower() not in hosts:
        raise Rejected(f"host not allowed; allowed: {', '.join(sorted(hosts))}")
    if not _REPO_PATH.match(u.path):
        raise Rejected("URL must look like https://host/owner/repo")
    return f"https://{u.hostname.lower()}{u.path.rstrip('/')}"


def clone(url: str, dest: str, timeout: int = 120) -> None:
    """Shallow clone into `dest`. No prompts, no hooks, no submodules."""
    env = {"PATH": os.environ.get("PATH", ""), "GIT_TERMINAL_PROMPT": "0", "HOME": os.environ.get("HOME", "/tmp"),
           "GIT_CONFIG_NOSYSTEM": "1"}
    try:
        subprocess.run(["git", "clone", "--depth", "1", "--single-branch", "--no-tags", "--no-recurse-submodules",
                        "-c", "core.hooksPath=/dev/null", "--", url, dest],
                       check=True, capture_output=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired as exc:
        raise Rejected("clone timed out") from exc
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        raise Rejected("could not clone that repository (is it public, and is git installed?)") from exc
