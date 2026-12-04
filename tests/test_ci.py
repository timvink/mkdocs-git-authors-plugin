"""Warnings for shallow clones on CI runners."""

import logging

import pytest

from mkdocs_git_authors_plugin.ci import raise_ci_warnings


@pytest.fixture
def repos(git_repo, tmp_path_factory):
    """A repository with three commits and a shallow clone of it."""
    for i in range(3):
        git_repo.commit("page.md", f"version {i}\n", mode="w")
    return git_repo.root, git_repo.shallow_clone(
        tmp_path_factory.mktemp("clone") / "shallow"
    )


def ci_warnings(caplog, root):
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        raise_ci_warnings(root)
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
