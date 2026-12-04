"""Running git."""

from pathlib import Path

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
    """Invalid UTF-8 is replaced and a final quote line is kept."""
    git_repo.commit("page.md", b"caf\xe9\n\n'", author="Jöhn <john@abc.com>")
    lines = parse_blame(runner.blame(git_repo.root / "page.md", cwd=git_repo.root))
    assert [(line.author, line.content) for line in lines] == [
        ("Jöhn", "caf\ufffd"),
        ("Jöhn", ""),
        ("Jöhn", "'"),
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


def test_commit_messages(git_repo, monkeypatch):
    git_repo.git("config", "format.pretty", "oneline")
    monkeypatch.setattr(runner, "COMMITS_PER_CALL", 2)
    co_authored = git_repo.commit(
        message="title\n\nbody", co_authors=("Jane <jane@abc.com>",)
    )
    shas = [
        co_authored,
        git_repo.commit(message="two"),
        git_repo.commit(message="three"),
    ]
    unknown = "1" * 40
    messages = runner.commit_messages([*shas, shas[0], unknown], cwd=git_repo.root)
    assert messages == {
        co_authored: "title\n\nbody\n\nCo-authored-by: Jane <jane@abc.com>\n",
        shas[1]: "two\n",
        shas[2]: "three\n",
    }
    assert runner.commit_messages([], cwd=git_repo.root) == {}


def test_repo_state(git_repo):
    empty = runner.repo_state(git_repo.root)
    assert empty.head is None and empty.mailmap_blob is None
    assert empty.attributes[1].parts[-2:] == ("git", "attributes")
    git_repo.write("page.md", "Hello\n")
    git_repo.git("add", "page.md")
    staged = runner.repo_state(git_repo.root)
    assert staged.index != empty.index
    git_repo.commit()
    sha = git_repo.commit()
    git_repo.git("config", "mailmap.file", "~/authors.txt")
    git_repo.git("replace", "--graft", sha)
    git_repo.git("config", "mailmap.blob", "HEAD:page.md")
    git_repo.git("config", "core.attributesFile", "attributes")
    state = runner.repo_state(git_repo.root)
    assert state.mailmap_blob == git_repo.git("rev-parse", "HEAD:page.md").strip()
    assert state.attributes[1] == git_repo.root / "attributes"
    assert state.head == sha
    assert state.config != staged.config
    assert state.replace_refs.startswith(f"refs/replace/{sha} ")
    assert Path.home() / "authors.txt" in state.files
    assert git_repo.root / ".git" / "MERGE_HEAD" in state.files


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


def test_is_untracked_new_takes_names_literally(git_repo):
    git_repo.commit("[a].md", "Hello\n")
    git_repo.write("a.md", "Hello\n")
    assert not runner.is_untracked_new(git_repo.root / "[a].md", cwd=git_repo.root)


def test_path_on_another_windows_drive(git_repo, monkeypatch):
    def relpath(path, start):
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(runner.os.path, "relpath", relpath)
    with pytest.raises(GitError):
        runner.blame(Path("D:/docs/page.md"), cwd=git_repo.root)
