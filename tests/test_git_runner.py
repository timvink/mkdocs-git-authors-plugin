"""Running git."""

import pytest

from mkdocs_git_authors_plugin.git import runner
from mkdocs_git_authors_plugin.git.porcelain import parse_blame
from mkdocs_git_authors_plugin.git.runner import GitError


def test_run_git_error(tmp_path):
    with pytest.raises(
        GitError, match="'git no-such-command' failed with return code 1"
    ):
        runner.run_git("no-such-command", cwd=tmp_path)


def test_git_not_installed(tmp_path, tmp_path_factory, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path_factory.mktemp("empty_path")))
    with pytest.raises(GitError, match="not installed"):
        runner.run_git("status", cwd=tmp_path)


def test_repo_root(git_repo):
    (git_repo.root / "sub").mkdir()
    assert runner.repo_root(git_repo.root / "sub").resolve() == git_repo.root.resolve()


def test_no_repository(tmp_path):
    with pytest.raises(GitError):
        runner.repo_root(tmp_path)


def test_shallow_clone(git_repo, tmp_path_factory):
    for i in range(3):
        git_repo.commit("page.md", f"{i}\n")
    shallow = git_repo.shallow_clone(tmp_path_factory.mktemp("clone") / "shallow")
    assert (runner.is_shallow(git_repo.root), runner.commit_count(git_repo.root)) == (
        False,
        3,
    )
    assert (runner.is_shallow(shallow), runner.commit_count(shallow)) == (True, 1)


def test_blame_output_is_kept_verbatim(git_repo):
    """Invalid UTF-8 is replaced and quotes and blank lines are kept."""
    git_repo.commit("page.md", b"caf\xe9\n'\n\n", author="Jöhn <john@abc.com>")
    lines = parse_blame(runner.blame(git_repo.root / "page.md", cwd=git_repo.root))
    assert [(line.author, line.content) for line in lines] == [
        ("Jöhn", "caf\ufffd"),
        ("Jöhn", "'"),
        ("Jöhn", ""),
    ]


def test_blame_ignore_revs(git_repo):
    git_repo.commit("page.md", "line 1\nline 2\n", author="Tim <tim@abc.com>")
    sha = git_repo.commit(
        "page.md", "line 1.1\nline 2.1\n", author="John <john@abc.com>", mode="w"
    )
    ignore_revs = git_repo.write("ignore-revs", sha + "\n")

    def authors(**kwargs):
        return [
            line.author
            for line in parse_blame(
                runner.blame(git_repo.root / "page.md", cwd=git_repo.root, **kwargs)
            )
        ]

    assert authors() == ["John", "John"]
    assert authors(ignore_revs=ignore_revs) == ["Tim", "Tim"]


def test_commit_message(git_repo):
    git_repo.git("config", "format.pretty", "oneline")
    sha = git_repo.commit(message="title\n\nbody", co_authors=("Jane <jane@abc.com>",))
    assert (
        runner.commit_message(sha, cwd=git_repo.root)
        == "title\n\nbody\n\nCo-authored-by: Jane <jane@abc.com>\n\n"
    )


@pytest.mark.parametrize(
    "path, has_commits, new",
    [
        ("staged.md", False, True),
        ("untracked.md", False, True),
        ("untracked.md", True, True),
        ("ignored.md", True, False),
        ("committed.md", True, False),
        ("missing.md", True, False),
    ],
)
def test_is_untracked_new(git_repo, path, has_commits, new):
    git_repo.write(".gitignore", "ignored.md\n")
    git_repo.write("committed.md", "Hello\n")
    if has_commits:
        git_repo.commit()
    if path != "missing.md":
        git_repo.write(path, "Hello\n")
    if path == "staged.md":
        git_repo.git("add", path)
    assert runner.is_untracked_new(git_repo.root / path, cwd=git_repo.root) == new


def test_is_untracked_new_outside_repository(git_repo, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "page.md"
    outside.write_text("Hello\n")
    assert not runner.is_untracked_new(outside, cwd=git_repo.root)
