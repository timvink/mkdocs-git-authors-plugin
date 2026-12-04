"""Pages inside git submodules are blamed in the submodule's own repository (#82)."""

import logging

import pytest

from mkdocs_git_authors_plugin import plugin
from mkdocs_git_authors_plugin.git import runner
from mkdocs_git_authors_plugin.git.porcelain import parse_blame

TIM = ("Tim", "tim@abc.com")
SUB = ("Sub", "sub@abc.com")
ANN = ("Ann", "ann@abc.com")
NOT_COMMITTED = ("Not Committed Yet", "not.committed.yet")


def page_authors(run, uri):
    return sorted(
        (a["name"], a["email"], a["lines"])
        for a in run.pages[uri].context["git_info"]["page_authors"]
    )


@pytest.fixture
def project(git_repo, add_submodule):
    """docs/index.md in the main repository, docs/sub/page.md in a submodule."""
    git_repo.commit("docs/index.md", "a\nb\n", author="Tim <tim@abc.com>")
    sub = add_submodule(git_repo, "docs/sub", [("page.md", "x\n", "Sub <sub@abc.com>")])
    # Not committed in the main repository, which still points at the first commit
    sub.commit(
        "page.md", "y\n", author="Tim <tim@abc.com>", co_authors=("Ann <ann@abc.com>",)
    )
    return git_repo, sub


@pytest.mark.parametrize("add_co_authors", [False, True])
def test_page_gets_submodule_authors(project, run_plugin, add_co_authors):
    repo, _ = project
    run = run_plugin(repo.root, add_co_authors=add_co_authors)
    expected = [(*SUB, 1), (*TIM, 1)]
    if add_co_authors:
        expected.insert(0, (*ANN, 1))
    assert page_authors(run, "sub/page.md") == expected
    assert page_authors(run, "index.md") == [(*TIM, 2)]


def test_site_totals_combine_repositories(project, run_plugin):
    repo, _ = project
    site = run_plugin(repo.root, add_co_authors=True).plugin._build.site
    assert site.lines == {"tim@abc.com": 3, "sub@abc.com": 1, "ann@abc.com": 1}
    assert site.total_lines == 4


def test_uncommitted_and_new_files(project, run_plugin, caplog):
    repo, sub = project
    sub.write("page.md", "z\n", mode="a")
    sub.write("new.md", "new\n")
    sub.write(".gitignore", "ignored.md\n")
    sub.write("ignored.md", "ignored\n")
    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        run = run_plugin(repo.root, add_co_authors=True)
    assert page_authors(run, "sub/page.md") == [
        (*ANN, 1),
        (*NOT_COMMITTED, 1),
        (*SUB, 1),
        (*TIM, 1),
    ]
    assert page_authors(run, "sub/new.md") == [(*NOT_COMMITTED, 1)]
    assert page_authors(run, "sub/ignored.md") == []
    assert [r.message for r in caplog.records] == [
        f"[git-authors-plugin] {sub.root / 'ignored.md'} has not been committed yet. Lines are not counted"
    ]


def test_parallel_output_is_identical(project, run_plugin, monkeypatch):
    repo, sub = project
    sub.write("page.md", "z\n", mode="a")
    monkeypatch.setattr(plugin, "_now", lambda: plugin.datetime(2030, 1, 1))
    runs = [
        {
            uri: page.context
            for uri, page in run_plugin(
                repo.root, add_co_authors=True, enable_parallel_processing=parallel
            ).pages.items()
        }
        for parallel in (True, False)
    ]
    assert runs[0] == runs[1]


def test_serve_cache_is_per_repository(project, run_plugin, make_plugin, git_calls):
    repo, sub = project
    serve = make_plugin(add_co_authors=True)

    def rebuild():
        run = run_plugin(repo.root, plugin=serve, command="serve")
        return git_calls(), run

    assert rebuild()[0] == (["index.md", "page.md"], 2)
    assert rebuild()[0] == ([], 0)

    # A new commit in the submodule only affects its pages
    sub.commit("page.md", "w\n", author="Sub <sub@abc.com>")
    (blamed, logs), run = rebuild()
    assert (blamed, logs) == (["page.md"], 1)
    assert page_authors(run, "sub/page.md") == [(*ANN, 1), (*SUB, 2), (*TIM, 1)]

    sub.write(".mailmap", "Subby <sub@abc.com>\n")
    (blamed, _), run = rebuild()
    assert blamed == ["page.md"]
    assert ("Subby", "sub@abc.com", 2) in page_authors(run, "sub/page.md")

    # Committing the new submodule commit in the main repository only affects its pages
    repo.commit(message="update submodule")
    assert rebuild()[0] == (["index.md"], 0)


def test_ignore_commits_in_all_repositories(project, run_plugin):
    """git blame skips the full hashes it does not know, such as the other repository's."""
    repo, sub = project
    bot = "Bot <bot@abc.com>"
    ignored = [
        repo.commit("docs/index.md", "a.1\nb.1\n", author=bot, mode="w"),
        sub.commit("page.md", "x.1\ny.1\n", author=bot, mode="w"),
    ]
    repo.write("ignore-revs", "".join(f"{sha}\n" for sha in ignored))
    run = run_plugin(repo.root, ignore_commits="ignore-revs")
    assert page_authors(run, "index.md") == [(*TIM, 2)]
    assert page_authors(run, "sub/page.md") == [(*SUB, 1), (*TIM, 1)]


def test_nested_repository(git_repo, init_repo, run_plugin):
    """A repository below the main one, without being a submodule."""
    git_repo.commit("docs/index.md", "a\n")
    init_repo(git_repo.root / "docs" / "nested").commit(
        "page.md", "n\n", author="Sub <sub@abc.com>"
    )
    run = run_plugin(git_repo.root)
    assert page_authors(run, "nested/page.md") == [(*SUB, 1)]
    assert page_authors(run, "index.md") == [(*TIM, 1)]


def test_invalid_nested_repository(git_repo, run_plugin):
    """Directories with a broken or empty .git are blamed in the main repository."""
    git_repo.commit("docs/vendored/page.md", "a\n")
    git_repo.write("docs/vendored/.git", "gitdir: /does/not/exist\n")
    git_repo.write("docs/empty/.git/.keep", "")
    git_repo.commit("docs/empty/page.md", "b\n")
    run = run_plugin(git_repo.root)
    assert page_authors(run, "empty/page.md") == [(*TIM, 1)]
    assert page_authors(run, "vendored/page.md") == [(*TIM, 1)]


def test_generated_page_with_edit_path_in_submodule(
    project, run_plugin, make_generated_file
):
    repo, _ = project

    def other_on_files(files):
        file = make_generated_file("generated.md", "")
        file.edit_uri = "sub/page.md"
        files.append(file)

    run = run_plugin(repo.root, other_on_files=other_on_files)
    assert page_authors(run, "generated.md") == [(*SUB, 1), (*TIM, 1)]


def test_broken_repository_inside_submodule(project, run_plugin):
    repo, sub = project
    sub.commit("vendor/page.md", "v\n", author="Sub <sub@abc.com>")
    sub.write("vendor/.git", "gitdir: /does/not/exist\n")
    run = run_plugin(repo.root)
    assert page_authors(run, "sub/vendor/page.md") == [(*SUB, 1)]


def test_build(project, write_mkdocs_yml, build):
    repo, sub = project
    sub.write("new.md", "{{ git_page_authors }}\n")
    sub.write("page.md", "{{ git_page_authors }}\n", mode="a")
    config = write_mkdocs_yml(
        repo.root, strict=True, plugins=[{"git-authors": {"add_co_authors": True}}]
    )
    site, output = build(config)
    assert "has not been committed yet" not in output
    page = (site / "sub" / "page" / "index.html").read_text()
    for name in ("Ann", "Sub", "Tim", "Not Committed Yet"):
        assert name in page
    assert "Not Committed Yet" in (site / "sub" / "new" / "index.html").read_text()


def test_runner_paths_are_relative_to_the_submodule(project):
    _, sub = project
    lines = parse_blame(runner.blame(sub.root / "page.md", cwd=sub.root))
    assert [line.author for line in lines] == ["Sub", "Tim"]
    sub.write("new.md", "new\n")
    assert runner.is_untracked_new(sub.root / "new.md", cwd=sub.root)
