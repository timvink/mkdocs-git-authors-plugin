"""Parallel blame, batched co-author lookup, and reusing blame output across `mkdocs serve` rebuilds."""

import logging
import math
import os
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from mkdocs_git_authors_plugin import cache, plugin
from mkdocs_git_authors_plugin.git import runner

NOW = datetime(2030, 6, 1, 12, tzinfo=timezone(timedelta(hours=2)))


@pytest.fixture
def git_calls(monkeypatch):
    """Count the pages blamed and the commit message lookups."""
    calls = {"blame": [], "log": 0}
    blame, commit_messages = runner.blame, runner.commit_messages

    def spy_blame(file, **kwargs):
        calls["blame"].append(file.name)
        return blame(file, **kwargs)

    def spy_commit_messages(shas, **kwargs):
        calls["log"] += 1
        return commit_messages(shas, **kwargs)

    monkeypatch.setattr(runner, "blame", spy_blame)
    monkeypatch.setattr(runner, "commit_messages", spy_commit_messages)

    def take():
        taken = sorted(calls["blame"]), calls["log"]
        calls["blame"].clear()
        calls["log"] = 0
        return taken

    return take


@pytest.fixture
def site(git_repo):
    """Several pages with co-authors, uncommitted lines, a new page and an ignored page."""
    authors = ["Tim <tim@abc.com>", "Jane <jane@abc.com>", "John <john@abc.com>"]
    for i in range(6):
        for page in range(i, 5):
            git_repo.commit(
                f"docs/page{page}.md",
                f"line {i}\n\n",
                author=authors[(i + page) % 3],
                co_authors=("Ann <ann@abc.com>",) if i % 2 else (),
            )
    git_repo.write("docs/page1.md", "uncommitted\n", mode="a")
    git_repo.write("docs/new.md", "new page\n")
    git_repo.write(".gitignore", "docs/ignored.md\n")
    git_repo.write("docs/ignored.md", "ignored\n")
    return git_repo


@pytest.mark.parametrize("add_co_authors", [False, True])
def test_parallel_output_is_identical(
    site, run_plugin, caplog, monkeypatch, add_co_authors
):
    monkeypatch.setattr(plugin, "_now", lambda: NOW)
    runs = {}
    for parallel in (True, False):
        caplog.clear()
        run = run_plugin(
            site.root,
            add_co_authors=add_co_authors,
            show_contribution=True,
            show_line_count=True,
            enable_parallel_processing=parallel,
        )
        pages = {uri: (page.html, page.context) for uri, page in run.pages.items()}
        runs[parallel] = pages, caplog.record_tuples
    assert runs[True] == runs[False]
    pages, logs = runs[True]
    assert len(pages) == 7
    ignored = site.root / "docs" / "ignored.md"
    message = f"[git-authors-plugin] {ignored} has not been committed yet. Lines are not counted"
    assert logs == [("mkdocs.plugins", logging.WARNING, message)]
    names = {a["name"] for a in pages["page0.md"][1]["git_info"]["site_authors"]}
    assert ("Ann" in names) == add_co_authors
    # Uncommitted lines, from git blame or new pages, are dated at the build's start
    for uri in ("page1.md", "new.md"):
        dates = {
            a["name"]: a["last_datetime"]
            for a in pages[uri][1]["git_info"]["page_authors"]
        }
        assert dates["Not Committed Yet"] == NOW.strftime("%c %z")


def test_parallel_blame_runs_concurrently(site, run_plugin, monkeypatch):
    """The first two pages are blamed at the same time, or the barrier times out."""
    barrier = threading.Barrier(2, timeout=10)
    calls = iter(range(100))
    blame = runner.blame

    def blame_together(file, **kwargs):
        if next(calls) < 2:
            barrier.wait()
        return blame(file, **kwargs)

    monkeypatch.setattr(runner, "blame", blame_together)
    run_plugin(site.root)
    assert not barrier.broken


def test_serial_blame_runs_one_page_at_a_time(site, run_plugin, monkeypatch):
    lock = threading.Lock()
    running, most = 0, 0
    blame = runner.blame

    def blame_alone(file, **kwargs):
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        time.sleep(0.01)
        with lock:
            running -= 1
        return blame(file, **kwargs)

    monkeypatch.setattr(runner, "blame", blame_alone)
    run_plugin(site.root, enable_parallel_processing=False)
    assert most == 1


def test_commit_messages_are_read_in_batches(site, run_plugin, monkeypatch):
    monkeypatch.setattr(runner, "COMMITS_PER_CALL", 4)
    batches = []
    run_git = runner.run_git

    def spy_run_git(*args, cwd):
        if args[0] == "log":
            batches.append([arg for arg in args if len(arg) == 40])
        return run_git(*args, cwd=cwd)

    monkeypatch.setattr(runner, "run_git", spy_run_git)
    run_plugin(site.root, add_co_authors=True)
    commits = site.git("rev-list", "HEAD").split()
    # Each commit once, in as few calls as the batch size allows
    assert sorted(sha for batch in batches for sha in batch) == sorted(commits)
    assert len(batches) == math.ceil(len(commits) / 4)
    assert [len(batch) for batch in batches] == [4, 4, 4, 3]


def test_clean_rebuild_runs_no_blame(git_repo, run_plugin, make_plugin, git_calls):
    git_repo.commit("docs/a.md", "a\n", co_authors=("Ann <ann@abc.com>",))
    git_repo.commit("docs/b.md", "b\n")
    plugin = make_plugin(add_co_authors=True)
    run_plugin(git_repo.root, plugin=plugin, command="serve")
    assert git_calls() == (["a.md", "b.md"], 1)
    run_plugin(git_repo.root, plugin=plugin, command="serve")
    assert git_calls() == ([], 0)


@pytest.fixture
def serve(site, run_plugin, make_plugin, git_calls):
    """Rebuild like `mkdocs serve`, with one plugin instance; return the pages blamed."""
    plugin = make_plugin()

    def rebuild(**options):
        errors, _ = plugin.load_config({"add_co_authors": True, **options})
        assert errors == []
        run = run_plugin(site.root, plugin=plugin, command="serve")
        return git_calls(), run

    rebuild()
    return rebuild


# new.md and ignored.md fail to blame, so they are blamed in every build
ALWAYS = ["ignored.md", "new.md"]
ALL = sorted([*ALWAYS, "page0.md", "page1.md", "page2.md", "page3.md", "page4.md"])


def test_unchanged_rebuild_reuses_blame(serve):
    (blamed, logs), _ = serve()
    assert blamed == ALWAYS and logs == 0


def test_new_commit_invalidates(site, serve):
    site.commit("docs/other.txt", "not a page\n")
    (blamed, logs), _ = serve()
    assert blamed == ALL
    # page1's lines are committed now, so only its co-authors are unknown
    assert logs == 1


def test_edited_page_invalidates(site, serve):
    page = site.root / "docs" / "page2.md"
    site.write("docs/page2.md", "edited\n", mode="a")
    (blamed, _), run = serve()
    assert blamed == sorted([*ALWAYS, "page2.md"])
    authors = run.pages["page2.md"].context["git_info"]["page_authors"]
    assert "Not Committed Yet" in [a["name"] for a in authors]

    # A change of the same size and modification time
    site.git("checkout", "--", "docs/page2.md")
    serve()
    content, stat = page.read_bytes(), page.stat()
    page.write_bytes(content.replace(b"line 0", b"LINE 0"))
    os.utime(page, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert serve()[0][0] == sorted([*ALWAYS, "page2.md"])


def test_index_change_invalidates(site, serve):
    site.git("add", "docs/new.md")
    assert serve()[0][0] == ALL


def test_git_config_invalidates(site, serve):
    site.git("config", "mailmap.file", "authors.txt")
    assert serve()[0][0] == ALL
    site.write("authors.txt", "Timothy <tim@abc.com>\n")
    (blamed, _), run = serve()
    assert blamed == ALL
    names = [
        a["name"] for a in run.pages["page0.md"].context["git_info"]["page_authors"]
    ]
    assert "Timothy" in names


def test_replaced_commit_invalidates_co_authors(site, serve):
    head = site.git("rev-parse", "HEAD").strip()
    commit = subprocess.run(
        ["git", "cat-file", "commit", head],
        cwd=site.root,
        capture_output=True,
        check=True,
    ).stdout
    # Bytes, so that Windows keeps the commit's line endings
    replacement = (
        subprocess.run(
            ["git", "hash-object", "-t", "commit", "-w", "--stdin"],
            cwd=site.root,
            input=commit + b"\nCo-authored-by: Bob <bob@abc.com>\n",
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .strip()
    )
    site.git("replace", head, replacement)
    (blamed, logs), run = serve()
    assert blamed == ALL and logs == 1
    names = [
        a["name"] for a in run.pages["page4.md"].context["git_info"]["page_authors"]
    ]
    assert "Bob" in names


@pytest.mark.parametrize("edited", ["page", "mailmap"])
def test_changes_while_blaming_are_not_reused(site, serve, monkeypatch, edited):
    page = site.root / "docs" / "page2.md"
    content = page.read_bytes()
    stat = page.stat()
    touched = (stat.st_atime_ns, stat.st_mtime_ns + 10**9)
    os.utime(page, ns=touched)
    blame = runner.blame

    def edit_while_blaming(file, **kwargs):
        output = blame(file, **kwargs)
        if file == page and edited == "page":
            page.write_bytes(content + b"edited\n")
        elif file == page:
            site.write(".mailmap", "Timothy <tim@abc.com>\n")
        return output

    monkeypatch.setattr(runner, "blame", edit_while_blaming)
    assert serve()[0][0] == sorted([*ALWAYS, "page2.md"])
    monkeypatch.setattr(runner, "blame", blame)

    # Back to the state before blaming: page2 is blamed again, the others are reused
    page.write_bytes(content)
    os.utime(page, ns=touched)
    (site.root / ".mailmap").unlink(missing_ok=True)
    assert serve()[0][0] == sorted([*ALWAYS, "page2.md"])
    assert serve()[0][0] == ALWAYS


def test_mailmap_invalidates(site, serve):
    site.write(".mailmap", "Timothy <tim@abc.com>\n")
    (blamed, _), run = serve()
    assert blamed == ALL
    names = [
        a["name"] for a in run.pages["page0.md"].context["git_info"]["page_authors"]
    ]
    assert "Timothy" in names


@pytest.mark.parametrize(
    "options",
    [{"copy_detection": 1}, {"ignore_commits": "ignore-revs"}],
)
def test_blame_options_invalidate(site, serve, options):
    site.write("ignore-revs", "")
    assert serve(**options)[0][0] == ALL


def test_ignore_commits_file_change_invalidates(site, serve):
    site.write("ignore-revs", "")
    serve(ignore_commits="ignore-revs")
    site.write("ignore-revs", site.git("rev-parse", "HEAD"))
    assert serve(ignore_commits="ignore-revs")[0][0] == ALL


def test_counting_options_reuse_blame(serve):
    (blamed, _), counted = serve()
    (blamed, _), not_counted = serve(count_empty_lines=False)
    assert blamed == ALWAYS
    lines = [
        a["lines"]
        for a in not_counted.pages["page0.md"].context["git_info"]["page_authors"]
    ]
    assert sum(lines) * 2 == sum(
        a["lines"]
        for a in counted.pages["page0.md"].context["git_info"]["page_authors"]
    )


def test_filter_attributes_bypass_the_cache(site, serve):
    site.write(".gitattributes", "*.md filter=lfs\n")
    assert serve()[0][0] == ALL
    assert serve()[0][0] == ALL


def test_nested_attributes_invalidate(site, serve):
    site.write("docs/.gitattributes", "*.md text\n")
    assert serve()[0][0] == ALL
    assert serve()[0][0] == ALWAYS


def test_missing_commit_is_retried(site, serve, monkeypatch, caplog):
    site.commit("docs/page0.md", "more\n")
    head = site.git("rev-parse", "HEAD").strip()
    commit_messages = runner.commit_messages

    def lose_head(shas, **kwargs):
        messages = commit_messages(shas, **kwargs)
        return {sha: m for sha, m in messages.items() if sha != head}

    monkeypatch.setattr(runner, "commit_messages", lose_head)
    assert serve()[0] == (ALL, 1)
    assert f"Commit {head} was not found" in caplog.text
    monkeypatch.setattr(runner, "commit_messages", commit_messages)
    # The commit added new.md, so only ignored.md fails to blame
    assert serve()[0] == (["ignored.md"], 1)
    assert serve()[0] == (["ignored.md"], 0)


def test_messages_read_while_commits_are_replaced_are_not_reused(
    site, serve, monkeypatch
):
    site.commit("docs/page0.md", "more\n")
    head = site.git("rev-parse", "HEAD").strip()
    commit_messages = runner.commit_messages

    def replace_while_reading(shas, **kwargs):
        messages = commit_messages(shas, **kwargs)
        site.git("replace", "--graft", head)
        return messages

    monkeypatch.setattr(runner, "commit_messages", replace_while_reading)
    serve()
    monkeypatch.setattr(runner, "commit_messages", commit_messages)
    site.git("replace", "-d", head)
    assert serve()[0] == (["ignored.md"], 1)


def test_pages_and_commits_leave_the_cache(serve):
    _, run = serve()
    plugin = run.plugin
    assert len(plugin._blame_cache) == 5
    commits = len(plugin._co_authors)
    serve(exclude=["page[1-4].md", "new.md", "ignored.md"])
    assert [path.name for path in plugin._blame_cache] == ["page0.md"]
    assert 0 < len(plugin._co_authors) < commits


def test_file_key(tmp_path):
    page = tmp_path / "page.md"
    assert cache.file_key(page) is None
    page.write_text("a")
    _, _, size, content = cache.file_key(page)
    assert size == 1 and len(content) == 64
    assert cache.file_key(tmp_path)[3] is None
    link = tmp_path / "link.md"
    try:
        link.symlink_to("page.md")
    except OSError:  # pragma: no cover - Windows without symlink rights
        pytest.skip("symlinks are not supported")
    assert cache.file_key(link)[3] == "page.md"


def test_attributes_files(tmp_path):
    root = tmp_path.resolve()
    page = tmp_path / "docs" / "sub" / "page.md"
    assert cache.attributes_files(page, tmp_path) == [
        root / ".gitattributes",
        root / "docs" / ".gitattributes",
        root / "docs" / "sub" / ".gitattributes",
    ]
    outside = tmp_path.parent / "page.md"
    assert cache.attributes_files(outside, tmp_path) == [root / ".gitattributes"]
