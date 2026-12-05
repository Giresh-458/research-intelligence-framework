"""Source changes are committed to GitHub from the app (Contents API).

These tests use a fake GitHub API: no network, no real token.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from core import sources_git as sg


@pytest.fixture()
def project(tmp_path, monkeypatch):
    """A throwaway project root with one sources file and no real git."""
    root = tmp_path / "repo"
    (root / "sources").mkdir(parents=True)
    (root / "core").mkdir()
    sample = root / "sources" / "labs_sources.yaml"
    sample.write_text("labs:\n- name: Example Lab\n  url: https://example.org/lab\n", encoding="utf-8")
    monkeypatch.setattr(sg, "_project_root", lambda: root)
    monkeypatch.setattr(sg, "_git", lambda args: "")
    monkeypatch.setenv("RIF_GITHUB_TOKEN", "pat-test")
    monkeypatch.setenv("RIF_SOURCES_REPO", "owner/repo")
    monkeypatch.setenv("RIF_SOURCES_BRANCH", "weekly-deploy")
    monkeypatch.delenv("RIF_SOURCES_GIT_PATH", raising=False)
    return root, sample


class FakeGitHub:
    """Stands in for urllib: one file, with sha/ETag semantics and conflict support."""

    def __init__(self, content: str | None = None):
        self.files: dict[str, tuple[str, str]] = {}
        if content is not None:
            self.files["sources/labs_sources.yaml"] = ("sha-1", content)
        self.requests: list[tuple[str, str, dict]] = []
        self.conflict_once = False
        self.status_override: int | None = None

    def __call__(self, url, token, *, method="GET", payload=None):
        self.requests.append((method, url, payload or {}))
        if self.status_override:
            return self.status_override, {"message": "forced"}
        key = "sources/labs_sources.yaml"
        if method == "GET":
            if key not in self.files:
                return 404, {"message": "Not Found"}
            sha, content = self.files[key]
            return 200, {"sha": sha, "content": base64.b64encode(content.encode()).decode()}
        if method == "PUT":
            if key in self.files and payload.get("sha") != self.files[key][0]:
                return 409, {"message": "sha does not match"}
            if self.conflict_once:
                self.conflict_once = False
                self.files[key] = ("sha-moved", self.files[key][1])
                return 409, {"message": "sha does not match"}
            self.files[key] = ("sha-new", base64.b64decode(payload["content"]).decode())
            return 201, {"content": {"sha": "sha-new"}}
        return 405, {"message": "method not allowed"}


def test_disabled_without_token(project, monkeypatch):
    monkeypatch.delenv("RIF_GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert not sg.is_enabled()
    result = sg.commit_files([project[1]])
    assert result.enabled is False and result.committed == [] and result.failures == []


def test_commits_a_new_source_file(project, monkeypatch):
    _root, sample = project
    fake = FakeGitHub()
    monkeypatch.setattr(sg, "_request", fake)

    assert sg.commit_file(sample) == "committed"
    assert fake.files["sources/labs_sources.yaml"][1] == sample.read_text(encoding="utf-8")
    methods = [method for method, _url, _payload in fake.requests]
    assert methods == ["GET", "PUT"]
    put_payload = fake.requests[1][2]
    assert put_payload["branch"] == "weekly-deploy"
    assert "sha" not in put_payload  # new file


def test_unchanged_file_is_not_recommitted(project, monkeypatch):
    _root, sample = project
    fake = FakeGitHub(content=sample.read_text(encoding="utf-8"))
    monkeypatch.setattr(sg, "_request", fake)

    assert sg.commit_file(sample) == "unchanged"
    assert [method for method, _u, _p in fake.requests] == ["GET"]


def test_existing_file_commit_uses_remote_sha(project, monkeypatch):
    _root, sample = project
    fake = FakeGitHub(content="labs: []\n")
    monkeypatch.setattr(sg, "_request", fake)

    assert sg.commit_file(sample) == "committed"
    assert fake.requests[1][2]["sha"] == "sha-1"


def test_conflict_is_retried_once_with_fresh_sha(project, monkeypatch):
    _root, sample = project
    fake = FakeGitHub(content="labs: []\n")
    fake.conflict_once = True
    monkeypatch.setattr(sg, "_request", fake)

    assert sg.commit_file(sample) == "committed"
    methods = [method for method, _url, _payload in fake.requests]
    assert methods == ["GET", "PUT", "GET", "PUT"]


def test_only_sources_files_may_be_committed(project, monkeypatch):
    root, _sample = project
    monkeypatch.setattr(sg, "_request", FakeGitHub())
    outside = root / "core" / "settings.yaml"
    outside.write_text("x: 1\n", encoding="utf-8")
    with pytest.raises(sg.SourcesGitError, match="only files under sources/"):
        sg.commit_file(outside)


def test_auth_failure_is_reported_not_raised_by_batch(project, monkeypatch):
    _root, sample = project
    fake = FakeGitHub()
    fake.status_override = 403
    monkeypatch.setattr(sg, "_request", fake)

    result = sg.commit_files([sample])
    assert result.enabled is True and result.committed == []
    assert result.failures and "403" in result.failures[0][1]
    assert "write this repository" in result.failures[0][1]


def test_git_path_prefix_is_applied(project, monkeypatch):
    _root, sample = project
    monkeypatch.setenv("RIF_SOURCES_GIT_PATH", "project/rif")
    fake = FakeGitHub()
    monkeypatch.setattr(sg, "_request", fake)

    sg.commit_file(sample)
    assert "/contents/project/rif/sources/labs_sources.yaml" in fake.requests[0][1]


def test_repo_is_read_from_the_git_remote(monkeypatch):
    monkeypatch.delenv("RIF_SOURCES_REPO", raising=False)
    monkeypatch.setattr(sg, "_git", lambda args: "git@github.com:mallikarjunreddyD/RIF.git"
                        if "get-url" in args else "weekly-deploy")
    assert sg.settings()["repo"] == "mallikarjunreddyD/RIF"
    assert sg.settings()["branch"] == "weekly-deploy"

    monkeypatch.setattr(sg, "_git", lambda args: "https://github.com/owner/repo.git"
                        if "get-url" in args else "main")
    assert sg.settings()["repo"] == "owner/repo"


def test_commit_config_never_exposes_the_token(project):
    config = sg.commit_config()
    assert config == {"enabled": True, "repo": "owner/repo", "branch": "weekly-deploy", "token_present": True}
    assert "pat-test" not in json.dumps(config)


def test_secrets_and_env_are_both_read(tmp_path, monkeypatch):
    monkeypatch.setattr(sg, "_git", lambda args: "")
    monkeypatch.delenv("RIF_GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN", "env-token")
    assert sg.settings()["token"] == "env-token"


def test_secrets_file_template_is_written(tmp_path):
    target = tmp_path / ".streamlit" / "secrets.toml"
    sg.write_secrets_example(target)
    text = target.read_text(encoding="utf-8")
    assert "RIF_GITHUB_TOKEN" in text and "RIF_SOURCES_BRANCH" in text


def test_secrets_template_is_git_ignored():
    text = Path(".gitignore").read_text(encoding="utf-8")
    assert ".streamlit/secrets.toml" in text
