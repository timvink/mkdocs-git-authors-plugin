"""
Edge cases of git blame parsing and author bookkeeping.
"""

import logging
from datetime import timedelta

import git as gitpython
import pytest

from mkdocs_git_authors_plugin import util
from mkdocs_git_authors_plugin.git.command import GitCommand, GitCommandError
from mkdocs_git_authors_plugin.git.repo import Repo
from test_util import DEFAULT_CONFIG


@pytest.fixture
def git_repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return gitpython.Repo.init(tmp_path)


def commit(r, path, content, name, email, message="commit"):
    with open(path, "a", encoding="utf-8", newline="") as f:
        f.write(content)
    r.index.add([str(path)])
    actor = gitpython.Actor(name, email)
    r.index.commit(message, author=actor, committer=actor)


def page_authors(path, **config):
    repo = Repo()
    repo.set_config({**DEFAULT_CONFIG, **config})
    page = repo.page(str(path))
    return repo, page, [(a.name(), a.email(), a.lines(page.path())) for a in page.get_authors()]


def test_file_name_with_spaces_and_unicode(git_repo, tmp_path):
    path = tmp_path / "sub dir" / "pägé wïth spaces ✓.md"
    path.parent.mkdir()
    commit(git_repo, path, "Hello\nWörld\n", "Jöhn Dœ", "john@abc.com")

    _, page, authors = page_authors(path)
    assert authors == [("Jöhn Dœ", "john@abc.com", 2)]
    assert page.total_lines() == 2


def test_uncommitted_lines_in_committed_file(git_repo, tmp_path):
    path = tmp_path / "page.md"
    commit(git_repo, path, "one\ntwo\n", "Tim", "tim@abc.com")
    with open(path, "a") as f:
        f.write("three\n")

    _, page, authors = page_authors(path)
    assert authors == [
        ("Not Committed Yet", "not.committed.yet", 1),
        ("Tim", "tim@abc.com", 2),
    ]
    assert page.total_lines() == 3


def test_mailmap_merges_identities(git_repo, tmp_path):
    """git blame applies .mailmap, so ignore_authors needs the canonical email."""
    path = tmp_path / "page.md"
    commit(git_repo, path, "one\n", "Tim", "tim@old.com")
    commit(git_repo, path, "two\n", "Tim Vink", "tim@new.com")
    (tmp_path / ".mailmap").write_text("Tim Vink <tim@new.com> <tim@old.com>\n")

    repo, _, authors = page_authors(path)
    assert authors == [("Tim Vink", "tim@new.com", 2)]
    assert [a.name() for a in repo.get_authors()] == ["Tim Vink"]

    assert page_authors(path, ignore_authors=["tim@old.com"])[2] == authors
    assert page_authors(path, ignore_authors=["tim@new.com"])[2] == []


def test_emails_are_case_insensitive(git_repo, tmp_path):
    path = tmp_path / "page.md"
    commit(git_repo, path, "one\n", "Tim", "Tim@ABC.com")
    commit(git_repo, path, "two\n", "Tim", "tim@abc.com")
    commit(git_repo, path, "three\n", "John", "john@abc.com")

    assert page_authors(path)[2] == [
        ("John", "john@abc.com", 1),
        ("Tim", "tim@abc.com", 2),
    ]
    # ignore_authors matches regardless of case
    assert page_authors(path, ignore_authors=["TIM@abc.COM"])[2] == [
        ("John", "john@abc.com", 1)
    ]


def test_co_authors(git_repo, tmp_path):
    path = tmp_path / "page.md"
    commit(git_repo, path, "one\n", "Tim", "tim@abc.com")
    commit(
        git_repo,
        path,
        "two\n",
        "Tim",
        "tim@abc.com",
        message="pair\n\n"
        # The commit author listed with different case is no extra author
        "Co-authored-by: Tim <TIM@abc.com>\n"
        "Co-authored-by: Jane <Jane@abc.com>\n"
        "Co-authored-by: Jane <jane@abc.com>\n"
        "Co-authored-by: Ignored <ignored@abc.com>\n"
        "Co-authored-by:  <empty-name@abc.com>\n",
    )

    _, page, authors = page_authors(
        path, add_co_authors=True, ignore_authors=["ignored@abc.com"]
    )
    assert authors == [("Jane", "jane@abc.com", 1), ("Tim", "tim@abc.com", 2)]
    # Co-authored lines count for each author, but only once in the total
    assert page.total_lines() == 2

    assert page_authors(path)[2] == [("Tim", "tim@abc.com", 2)]


def test_ignored_authors_left_out_of_site_authors(git_repo, tmp_path):
    path = tmp_path / "page.md"
    commit(git_repo, path, "one\n", "Tim", "tim@abc.com")
    commit(git_repo, path, "two\n", "John", "john@abc.com")
    # Lines that are not counted give no authorship either
    commit(git_repo, path, "\n", "Jane", "jane@abc.com")

    repo, page, authors = page_authors(
        path, ignore_authors=["john@abc.com"], count_empty_lines=False
    )
    assert authors == [("Tim", "tim@abc.com", 1)]
    assert [a.name() for a in repo.get_authors()] == ["Tim"]


@pytest.mark.parametrize("strict, level", [(True, logging.WARNING), (False, logging.INFO)])
def test_failing_blame_is_logged(
    git_repo, tmp_path, caplog, monkeypatch, strict, level
):
    # A mkdocs build earlier in the session stops propagation to caplog
    monkeypatch.setattr(logging.getLogger("mkdocs"), "propagate", True)
    path = tmp_path / "page.md"
    commit(git_repo, path, "one\n", "Tim", "tim@abc.com")

    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        _, page, authors = page_authors(
            path, strict=strict, ignore_commits=str(tmp_path / "missing")
        )

    assert authors == []
    assert page.total_lines() == 0
    assert [r.levelno for r in caplog.records if "not been committed" in r.message] == [
        level
    ]


def test_missing_page_and_page_outside_repo(git_repo, tmp_path, tmp_path_factory):
    """Pages git cannot blame and that are not new files in the repo have no authors."""
    commit(git_repo, tmp_path / "page.md", "one\n", "Tim", "tim@abc.com")
    outside = tmp_path_factory.mktemp("outside") / "page.md"
    outside.write_text("one\n")

    for path in (tmp_path / "missing.md", outside):
        _, page, authors = page_authors(path)
        assert authors == []
        assert page.total_lines() == 0


@pytest.mark.parametrize(
    "tz, offset",
    [
        ("+0000", timedelta(0)),
        ("+0100", timedelta(hours=1)),
        ("+0530", timedelta(hours=5, minutes=30)),
        ("-0330", -timedelta(hours=3, minutes=30)),
        ("-1000", -timedelta(hours=10)),
        ("+1245", timedelta(hours=12, minutes=45)),
    ],
)
def test_commit_datetime_timezones(tz, offset):
    dt = util.commit_datetime("1580742131", tz)
    assert dt.utcoffset() == offset
    assert dt.timestamp() == 1580742131
    assert util.commit_datetime_string(dt).endswith(tz)


def test_git_command_output_before_run():
    with pytest.raises(GitCommandError):
        GitCommand("status").stdout()


def test_git_command_error():
    with pytest.raises(GitCommandError, match="Return code"):
        GitCommand("no-such-command").run()
