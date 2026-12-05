"""Commit source-file changes to GitHub from the hosted UI.

The Streamlit deployment has an ephemeral filesystem: a source added in the app
would disappear on the next redeploy. When a token is configured, every approved
source change is also written to the repository through GitHub's Contents API, so
the source is permanent and the lab server picks it up on its next `git pull`.

Configuration (Streamlit secrets or environment):
    RIF_GITHUB_TOKEN      fine-grained PAT, Contents: Read and write (preferred)
    GITHUB_TOKEN          fallback name for the same token
    RIF_SOURCES_REPO      "owner/repo"            (default: git remote of this checkout)
    RIF_SOURCES_BRANCH    branch to commit to     (default: current branch)
    RIF_SOURCES_GIT_PATH  repository path of the project root (default: "")

Without a token the module is inert: the app keeps working locally and the UI
says the change is local only.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

API_ROOT = "https://api.github.com"
# Only source configuration is ever written from the app.
ALLOWED_DIR = "sources"
DEFAULT_MESSAGE = "Add source from the RIF app"


class SourcesGitError(RuntimeError):
    pass


@dataclass
class CommitResult:
    committed: list[str]
    skipped: list[str]
    failures: list[tuple[str, str]]
    enabled: bool

    @property
    def ok(self) -> bool:
        return not self.failures


def _secret(name: str) -> str:
    """A setting from Streamlit secrets, then the environment."""
    try:  # outside Streamlit (tests, CLI) this import or access can fail
        import streamlit as st

        value = st.secrets.get(name)  # type: ignore[attr-defined]
        if value:
            return str(value).strip()
    except Exception:
        pass
    return os.environ.get(name, "").strip()


def _project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _git(args: list[str]) -> str:
    try:
        completed = subprocess.run(
            ["git", *args], cwd=_project_root(), capture_output=True, text=True, timeout=20
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return completed.stdout.strip() if completed.returncode == 0 else ""


def _repo_from_remote() -> str:
    url = _git(["remote", "get-url", "origin"])
    if not url:
        return ""
    if url.startswith("git@") and ":" in url:
        url = url.split(":", 1)[1]
    else:
        parts = urllib.parse.urlsplit(url)
        url = parts.path.lstrip("/") if parts.scheme else url
    return url.removesuffix(".git").strip("/")


def settings() -> dict[str, str]:
    token = _secret("RIF_GITHUB_TOKEN") or _secret("GITHUB_TOKEN")
    repo = _secret("RIF_SOURCES_REPO") or _repo_from_remote()
    branch = _secret("RIF_SOURCES_BRANCH") or _git(["rev-parse", "--abbrev-ref", "HEAD"]) or "main"
    prefix = _secret("RIF_SOURCES_GIT_PATH").strip("/")
    return {"token": token, "repo": repo, "branch": branch, "prefix": prefix}


def is_enabled() -> bool:
    cfg = settings()
    return bool(cfg["token"] and cfg["repo"])


def _api_url(repo: str, path: str, branch: str) -> str:
    return f"{API_ROOT}/repos/{repo}/contents/{urllib.parse.quote(path)}?ref={urllib.parse.quote(branch)}"


def _request(url: str, token: str, *, method: str = "GET", payload: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(
        url,
        data=body,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "RIF-source-sync/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(raw) if raw.strip() else {}
        except json.JSONDecodeError:
            data = {"message": raw[:300]}
        return exc.code, data if isinstance(data, dict) else {"message": raw[:300]}


def _relative_to_prefix(path: Path, prefix: str) -> str:
    try:
        relative = path.resolve().relative_to(_project_root().resolve()).as_posix()
    except ValueError as exc:
        raise SourcesGitError(f"{path} is outside the project directory.") from exc
    return f"{prefix}/{relative}" if prefix else relative


def _permission_hint(status: int) -> str:
    if status in (401, 403):
        return "check that the token is valid and can write this repository (Contents: Read and write)"
    if status == 404:
        return "check RIF_SOURCES_REPO and RIF_SOURCES_BRANCH (a private repo also needs a token with access)"
    return ""


def _read_remote(path: str, cfg: dict[str, str]) -> tuple[str | None, str | None]:
    """(sha, decoded content) of the file on the branch, or (None, None) if absent."""
    status, data = _request(_api_url(cfg["repo"], path, cfg["branch"]), cfg["token"])
    if status == 404:
        # The Contents API answers 404 when the path does not exist on that branch
        # (and also when the repo/branch is wrong; the PUT then reports it clearly).
        return None, None
    if status != 200:
        detail = str(data.get("message") or "").strip()
        hint = _permission_hint(status) or detail
        raise SourcesGitError(f"GitHub returned HTTP {status} reading {path}: {hint}".strip())
    content = str(data.get("content") or "").replace("\n", "")
    try:
        decoded = base64.b64decode(content).decode("utf-8") if content else ""
    except (ValueError, UnicodeDecodeError):
        decoded = ""
    return str(data.get("sha") or ""), decoded


def commit_file(path: Path, message: str | None = None) -> str:
    """Commit one file; returns "committed", "unchanged", or raises SourcesGitError.

    Line endings are normalised to LF so the repository stays consistent no matter
    which OS the app runs on, and so an unchanged file is recognised as unchanged.
    """
    cfg = settings()
    if not cfg["token"] or not cfg["repo"]:
        raise SourcesGitError("GitHub sync is not configured.")
    if not path.exists():
        raise SourcesGitError(f"{path} does not exist.")
    if ALLOWED_DIR not in path.resolve().parts:
        raise SourcesGitError(f"Refusing to commit {path}: only files under {ALLOWED_DIR}/ are synced.")

    remote_path = _relative_to_prefix(path, cfg["prefix"])
    local_text = path.read_bytes().replace(b"\r\n", b"\n")
    sha, remote_text = _read_remote(remote_path, cfg)
    if remote_text is not None and remote_text.encode("utf-8").replace(b"\r\n", b"\n") == local_text:
        return "unchanged"

    payload: dict[str, Any] = {
        "message": message or DEFAULT_MESSAGE,
        "content": base64.b64encode(local_text).decode("ascii"),
        "branch": cfg["branch"],
    }
    if sha:
        payload["sha"] = sha

    status, data = _request(_api_url(cfg["repo"], remote_path, cfg["branch"]), cfg["token"],
                            method="PUT", payload=payload)
    if status in (200, 201):
        return "committed"
    if status in (409, 422):
        # Someone else changed the file between our GET and PUT: re-read and retry once.
        time.sleep(0.5)
        sha, _ = _read_remote(remote_path, cfg)
        payload.pop("sha", None)
        if sha:
            payload["sha"] = sha
        status, data = _request(_api_url(cfg["repo"], remote_path, cfg["branch"]), cfg["token"],
                                method="PUT", payload=payload)
        if status in (200, 201):
            return "committed"
    detail = str(data.get("message") or "").strip()
    raise SourcesGitError(
        f"GitHub returned HTTP {status} writing {remote_path}: {_permission_hint(status) or detail}".strip()
    )


def commit_files(paths: list[Path], message: str | None = None) -> CommitResult:
    """Commit each path; never raises, so a failed sync cannot lose a local change."""
    if not is_enabled():
        return CommitResult([], [], [], enabled=False)
    committed: list[str] = []
    skipped: list[str] = []
    failures: list[tuple[str, str]] = []
    for path in dict.fromkeys(Path(p) for p in paths):
        try:
            outcome = commit_file(path, message)
        except Exception as exc:  # reported to the user, not raised
            failures.append((str(path), str(exc)))
        else:
            (committed if outcome == "committed" else skipped).append(str(path))
    return CommitResult(committed, skipped, failures, enabled=True)


def commit_config() -> dict[str, Any]:
    """Safe-to-display configuration (never the token itself)."""
    cfg = settings()
    return {
        "enabled": bool(cfg["token"] and cfg["repo"]),
        "repo": cfg["repo"],
        "branch": cfg["branch"],
        "token_present": bool(cfg["token"]),
    }


def source_files_for(agent: str) -> list[Path]:
    """The YAML file an agent's sources live in."""
    from core.user_sources import AGENT_FILES, SOURCES_DIR

    spec = AGENT_FILES.get(agent)
    return [SOURCES_DIR / spec[0]] if spec else []


def commit_for_agents(agents: list[str], message: str | None = None) -> CommitResult:
    paths: list[Path] = []
    for agent in dict.fromkeys(agents):
        paths.extend(source_files_for(agent))
    return commit_files(paths, message)


def write_secrets_example(path: Path) -> None:
    """Write a commented secrets template (documentation helper, used by tests)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# Copy to .streamlit/secrets.toml (local) or paste into Streamlit Cloud → App → Secrets.\n"
        "# Never commit the real file: .streamlit/secrets.toml is git-ignored.\n"
        'RIF_GITHUB_TOKEN = "github_pat_..."   # fine-grained PAT: Contents = Read and write\n'
        'RIF_SOURCES_REPO = "owner/repo"\n'
        'RIF_SOURCES_BRANCH = "main"\n'
        'RIF_SOURCES_GIT_PATH = ""\n',
        encoding="utf-8",
    )


def _yaml_loads(text: str) -> bool:
    try:
        yaml.safe_load(text)
        return True
    except yaml.YAMLError:
        return False
