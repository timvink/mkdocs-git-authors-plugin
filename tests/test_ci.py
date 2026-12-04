"""
Warnings for shallow clones on CI runners.
"""

import logging
import subprocess

import git as gitpython
import pytest

from mkdocs_git_authors_plugin.ci import raise_ci_warnings

CI_ENV_VARS = ["GITLAB_CI", "GITHUB_ACTIONS", "BITBUCKET_BUILD_NUMBER", "TF_BUILD", "CI"]


@pytest.fixture
def repos(tmp_path, monkeypatch):
    """A full repository with three commits and a shallow clone of it."""
    for var in CI_ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    full = tmp_path / "full"
    r = gitpython.Repo.init(full)
    actor = gitpython.Actor("Tim", "tim@abc.com")
    for i in range(3):
        (full / "page.md").write_text(f"version {i}\n")
        r.index.add(["page.md"])
        r.index.commit(f"commit {i}", author=actor, committer=actor)

    shallow = tmp_path / "shallow"
    # --depth only works for file:// URLs
    subprocess.run(
        ["git", "clone", "-q", "--depth", "1", full.as_uri(), str(shallow)], check=True
    )
    return full, shallow


def ci_warnings(caplog, path):
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        raise_ci_warnings(str(path))
    return [r.message for r in caplog.records]


@pytest.mark.parametrize(
    "env_var, provider",
    [
        ("GITLAB_CI", "GitLab"),
        ("GITHUB_ACTIONS", "GitHub Actions"),
        ("BITBUCKET_BUILD_NUMBER", "bitbucket"),
        ("TF_BUILD", "Azure"),
    ],
)
def test_shallow_clone_warning(repos, caplog, monkeypatch, env_var, provider):
    full, shallow = repos
    monkeypatch.setenv(env_var, "true")
    # Generic variable set by most CI providers
    monkeypatch.setenv("CI", "true")

    warnings = ci_warnings(caplog, shallow)
    assert len(warnings) == 1
    assert provider in warnings[0]

    assert ci_warnings(caplog, full) == []


def test_no_warning_outside_ci(repos, caplog):
    _, shallow = repos
    assert ci_warnings(caplog, shallow) == []
