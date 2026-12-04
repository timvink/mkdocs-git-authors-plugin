"""The plugin's public contracts, driven through its events in build order."""

import logging
import os

import pytest
from mkdocs.plugins import BasePlugin
from mkdocs.structure.files import File, Files
from mkdocs.structure.pages import Page

TAGS = "{{ git_page_authors }} {{ git_site_authors }}"
BUG = pytest.mark.xfail(strict=True, reason="bug fixed by the refactor")


def page_authors(run, uri="page.md"):
    return [(a["name"], a["email"], a["lines"]) for a in run.pages[uri].context["git_info"]["page_authors"]]


def site_authors(run, uri="page.md"):
    return [a["name"] for a in run.pages[uri].context["git_info"]["site_authors"]]


@pytest.fixture
def two_pages(git_repo):
    git_repo.commit("docs/a.md", "one\ntwo\n", author="Tim <Tim@ABC.com>")
    git_repo.commit("docs/a.md", "three\n", author="John <john@abc.com>")
    git_repo.commit("docs/b.md", "four\n", author="Jane <jane@abc.com>")
    git_repo.commit("docs/a.md", "five\n", author="Tim <tim@abc.com>")
    return git_repo


def test_git_info(two_pages, run_plugin):
    run = run_plugin(two_pages.root)
    date = [d.strftime("%c %z") for d in two_pages.dates]

    info = run.pages["a.md"].context["git_info"]
    john = {"name": "John", "email": "john@abc.com", "lines_all_pages": 1, "contribution_all_pages": "20.0%"}
    tim = {"name": "Tim", "email": "tim@abc.com", "lines_all_pages": 3, "contribution_all_pages": "60.0%"}
    jane = {"name": "Jane", "email": "jane@abc.com", "lines_all_pages": 1, "contribution_all_pages": "20.0%"}
    assert info["page_authors"] == [
        {**john, "last_datetime": date[1], "lines": 1, "contribution": "25.0%"},
        {**tim, "last_datetime": date[3], "lines": 3, "contribution": "75.0%"},
    ]
    # Site authors with their contribution to the current page
    assert info["site_authors"] == [
        {**jane, "last_datetime": None, "lines": 0, "contribution": "0.0%"},
        {**john, "last_datetime": date[1], "lines": 1, "contribution": "25.0%"},
        {**tim, "last_datetime": date[3], "lines": 3, "contribution": "75.0%"},
    ]


def test_page_and_site_authors_html(two_pages, run_plugin):
    run = run_plugin(two_pages.root)
    page = (
        "<span class='git-page-authors git-authors'>"
        "<a href='mailto:john@abc.com'>John</a>, <a href='mailto:tim@abc.com'>Tim</a></span>"
    )
    site = (
        "\n<span class='git-authors'>\n    <ul>\n        "
        '\n    <li><a href="mailto:jane@abc.com">Jane</a></li>\n    '
        '\n    <li><a href="mailto:john@abc.com">John</a></li>\n    '
        '\n    <li><a href="mailto:tim@abc.com">Tim</a></li>\n    '
        "\n    </ul>\n</span>\n    "
    )
    rendered = run.pages["a.md"]
    assert rendered.context["git_page_authors"] == page
    assert rendered.context["git_site_authors"] == site


def test_html_options(two_pages, run_plugin):
    run = run_plugin(
        two_pages.root,
        show_contribution=True,
        show_line_count=True,
        href="https://chat/{name}?{email}",
    )
    context = run.pages["a.md"].context
    assert context["git_page_authors"] == (
        "<span class='git-page-authors git-authors'>"
        "<a href='https://chat/Tim?tim@abc.com'>Tim</a> (75.0%), "
        "<a href='https://chat/John?john@abc.com'>John</a> (25.0%)</span>"
    )
    assert '<li><a href="https://chat/Tim?tim@abc.com">Tim</a>: 3 lines (60.0%)</li>' in context["git_site_authors"]
    # The contribution is only shown with more than one page author
    assert run.pages["b.md"].context["git_page_authors"] == (
        "<span class='git-page-authors git-authors'><a href='https://chat/Jane?jane@abc.com'>Jane</a></span>"
    )

    context = run_plugin(two_pages.root, show_email_address=False).pages["a.md"].context
    assert context["git_page_authors"] == "<span class='git-page-authors git-authors'>John, Tim</span>"
    assert "<li>Tim</li>" in context["git_site_authors"]


def test_tags_in_page_content(two_pages, run_plugin):
    two_pages.commit("docs/tags.md", "{{git_page_authors}} {{ GIT_SITE_AUTHORS  }} {{ git_authors }}\n")
    run = run_plugin(two_pages.root)
    rendered = run.pages["tags.md"]
    assert rendered.html == (
        f"{rendered.context['git_page_authors']} {rendered.context['git_site_authors']} {{{{ git_authors }}}}\n"
    )


def test_empty_page(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "")
    run = run_plugin(git_repo.root, show_contribution=True)
    rendered = run.pages["page.md"]
    assert rendered.context["git_info"]["page_authors"] == []
    assert rendered.context["git_page_authors"] == "<span class='git-page-authors git-authors'></span>"
    assert rendered.context["git_site_authors"] == "\n<span class='git-authors'>\n    <ul>\n        \n    </ul>\n</span>\n    "


@pytest.mark.parametrize(
    "options, order",
    [
        ({}, ["Zed", "anna", "bob"]),
        ({"sort_authors_by": "contribution"}, ["bob", "anna", "Zed"]),
        ({"show_contribution": True}, ["bob", "anna", "Zed"]),
        ({"show_line_count": True}, ["bob", "anna", "Zed"]),
    ],
)
def test_sort_authors(git_repo, run_plugin, options, order):
    git_repo.commit("docs/page.md", "1\n", author="anna <anna@abc.com>")
    git_repo.commit("docs/page.md", "1\n2\n3\n", author="bob <bob@abc.com>")
    git_repo.commit("docs/page.md", "1\n", author="Zed <zed@abc.com>")
    run = run_plugin(git_repo.root, **options)
    # Ties keep the order in which authors were first seen
    assert [a[0] for a in page_authors(run)] == order
    assert site_authors(run) == order


@pytest.mark.parametrize(
    "threshold, page, site",
    [
        (0, ["Big", "Mid", "Tiny"], ["Mid", "Big", "Tiny"]),
        (4, ["Big", "Mid"], ["Mid", "Big"]),
        (5, ["Big"], ["Mid", "Big"]),
        (100, [], []),
    ],
)
def test_authorship_threshold(git_repo, run_plugin, threshold, page, site):
    git_repo.commit("docs/page.md", "x\n" * 95, author="Big <big@abc.com>")
    git_repo.commit("docs/page.md", "x\n" * 4, author="Mid <mid@abc.com>")
    git_repo.commit("docs/page.md", "x\n", author="Tiny <tiny@abc.com>")
    git_repo.commit("docs/other.md", "x\n" * 100, author="Mid <mid@abc.com>")
    run = run_plugin(git_repo.root, sort_authors_by="contribution", authorship_threshold_percent=threshold)
    assert [a[0] for a in page_authors(run)] == page
    assert site_authors(run) == site
    # Does not apply to a single author
    assert page_authors(run, "other.md") == [("Mid", "mid@abc.com", 100)]


def test_first_name_wins_and_emails_are_lowercased(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "one\n", author="Tim <Tim@ABC.com>")
    git_repo.commit("docs/page.md", "two\n", author="Tim Vink <tim@abc.com>")
    run = run_plugin(git_repo.root)
    assert page_authors(run) == [("Tim", "tim@abc.com", 2)]


def test_ignore_authors(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "one\n", author="Tim <tim@abc.com>")
    git_repo.commit("docs/page.md", "two\n", author="John <John@abc.com>")
    run = run_plugin(git_repo.root, ignore_authors=["JOHN@abc.com"])
    assert page_authors(run) == [("Tim", "tim@abc.com", 1)]
    assert site_authors(run) == ["Tim"]
    assert run.pages["page.md"].context["git_info"]["page_authors"][0]["contribution"] == "100.0%"


@pytest.mark.parametrize(
    "count_empty_lines, total, lines",
    [
        (False, 3, {"Alice": 2, "Dave": 1}),
        (True, 10, {"Alice": 3, "Bob": 2, "Carol": 2, "Erin": 1, "Dave": 2}),
    ],
)
def test_count_empty_lines(git_repo, run_plugin, count_empty_lines, total, lines):
    for name, content in [
        ("Alice", b"Alice line\n\nAlice line\n"),
        ("Bob", b"\n\n"),
        ("Carol", b"   \n\t\n"),
        ("Erin", b"\r\n"),
        ("Dave", b"\nDave line\n"),
    ]:
        git_repo.commit("docs/page.md", content, author=f"{name} <{name.lower()}@abc.com>")
    run = run_plugin(git_repo.root, count_empty_lines=count_empty_lines, sort_authors_by="name")
    authors = run.pages["page.md"].context["git_info"]["page_authors"]
    assert {a["name"]: a["lines"] for a in authors} == lines
    # Authors without counted lines are not site authors
    assert site_authors(run) == sorted(lines)
    assert sum(a["lines"] for a in authors) == total


def test_co_authors(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "one\n", author="Tim <tim@abc.com>")
    git_repo.commit(
        "docs/page.md",
        "two\n",
        author="Tim <tim@abc.com>",
        co_authors=(
            # The commit author listed with different case is no extra author
            "Tim <TIM@abc.com>",
            "Jane <Jane@abc.com>",
            "Jane <jane@abc.com>",
            "Ignored <ignored@abc.com>",
            " <empty-name@abc.com>",
        ),
    )
    run = run_plugin(git_repo.root, add_co_authors=True, ignore_authors=["ignored@abc.com"])
    assert page_authors(run) == [("Jane", "jane@abc.com", 1), ("Tim", "tim@abc.com", 2)]
    # Co-authored lines count for each author, but only once in the total
    contributions = [a["contribution"] for a in run.pages["page.md"].context["git_info"]["page_authors"]]
    assert contributions == ["50.0%", "100.0%"]

    assert page_authors(run_plugin(git_repo.root)) == [("Tim", "tim@abc.com", 2)]


def test_co_authors_are_seen_before_the_commit_author(git_repo, run_plugin):
    """The first name seen for an email wins, and co-authors are seen first."""
    git_repo.commit(
        "docs/page.md", "one\n", author="Tim <tim@abc.com>", co_authors=("Jane <jane@abc.com>",)
    )
    git_repo.commit("docs/page.md", "two\n", author="Jane Doe <jane@abc.com>")
    run = run_plugin(git_repo.root, add_co_authors=True, sort_authors_by="contribution")
    assert page_authors(run) == [("Jane", "jane@abc.com", 2), ("Tim", "tim@abc.com", 1)]
    # Tied site authors keep the order in which they were seen
    git_repo.commit("docs/page.md", "three\n", author="Tim <tim@abc.com>")
    run = run_plugin(git_repo.root, add_co_authors=True, sort_authors_by="contribution")
    assert site_authors(run) == ["Jane", "Tim"]


def test_ignore_commits(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "line 1\nline 2\n", author="Tim <tim@abc.com>")
    sha = git_repo.commit("docs/page.md", "line 1.1\nline 2.1\n", author="John <john@abc.com>", mode="w")
    assert page_authors(run_plugin(git_repo.root)) == [("John", "john@abc.com", 2)]

    (git_repo.root / "ignored_commits.txt").write_text(sha + "\n")
    run = run_plugin(git_repo.root, ignore_commits=str(git_repo.root / "ignored_commits.txt"))
    assert page_authors(run) == [("Tim", "tim@abc.com", 2)]


def test_copy_detection(git_repo, run_plugin):
    """Lines copied from another file are attributed to their original authors."""

    def lines(name):
        # Copy detection ignores short blocks, so use long lines
        return "".join(f"{name} wrote this fairly long line of documentation text number {i}\n" for i in range(6))

    git_repo.commit("big.md", lines("Alice"), author="Alice <alice@abc.com>")
    git_repo.commit("big.md", lines("Bob") + lines("Erin"), author="Bob <bob@abc.com>")
    content = (git_repo.root / "big.md").read_text().splitlines(keepends=True)
    (git_repo.root / "big.md").unlink()
    for i in range(3):
        git_repo.write(f"docs/part{i}.md", "".join(content[i * 6 : i * 6 + 6]))
    git_repo.commit(author="Carol <carol@abc.com>", message="split")
    git_repo.commit("docs/copy.md", (git_repo.root / "docs/part2.md").read_text(), author="Dave <dave@abc.com>")

    def authors(uri, copy_detection):
        return [a[0] for a in page_authors(run_plugin(git_repo.root, copy_detection=copy_detection), uri)]

    assert authors("part1.md", 0) == ["Carol"]
    assert authors("part1.md", 1) == ["Bob"]
    assert authors("copy.md", 1) == ["Dave"]
    assert authors("copy.md", 2) == ["Bob"]
    assert authors("copy.md", 3) == ["Bob"]


def test_mailmap(git_repo, run_plugin):
    """git blame applies .mailmap, so ignore_authors needs the canonical email."""
    git_repo.commit("docs/page.md", "one\n", author="Tim <tim@old.com>")
    git_repo.commit("docs/page.md", "two\n", author="Tim Vink <tim@new.com>")
    git_repo.write(".mailmap", "Tim Vink <tim@new.com> <tim@old.com>\n")

    assert page_authors(run_plugin(git_repo.root)) == [("Tim Vink", "tim@new.com", 2)]
    assert page_authors(run_plugin(git_repo.root, ignore_authors=["tim@old.com"])) == [("Tim Vink", "tim@new.com", 2)]
    assert page_authors(run_plugin(git_repo.root, ignore_authors=["tim@new.com"])) == []


def test_unicode_and_spaces_in_path_and_name(git_repo, run_plugin):
    git_repo.commit("docs/sub dir/pägé wïth spaces ✓.md", "Hello\nWörld\n", author="Jöhn Dœ <john@abc.com>")
    run = run_plugin(git_repo.root)
    assert page_authors(run, "sub dir/pägé wïth spaces ✓.md") == [("Jöhn Dœ", "john@abc.com", 2)]


def test_uncommitted_lines(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "one\ntwo\n")
    git_repo.write("docs/page.md", "three\n", mode="a")
    run = run_plugin(git_repo.root)
    assert page_authors(run) == [("Not Committed Yet", "not.committed.yet", 1), ("Tim", "tim@abc.com", 2)]


def test_new_files(git_repo, run_plugin, caplog):
    """New pages are attributed to 'Not Committed Yet', ignored pages get no authors."""
    git_repo.write(".gitignore", "ignored.md\n")
    git_repo.write("docs/staged.md", "Hello\nWorld\n")
    git_repo.git("add", "-A")
    # Staged file in a repository without commits
    assert page_authors(run_plugin(git_repo.root), "staged.md") == [
        ("Not Committed Yet", "not.committed.yet", 2)
    ]

    git_repo.commit()
    git_repo.write("docs/untracked.md", "Hello\n")
    git_repo.write("docs/ignored.md", "Hello\n")
    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        # Uncommitted lines have no commit message to read co-authors from
        run = run_plugin(git_repo.root, add_co_authors=True)
    assert page_authors(run, "untracked.md") == [("Not Committed Yet", "not.committed.yet", 1)]
    assert page_authors(run, "ignored.md") == []
    assert run.pages["ignored.md"].context["git_page_authors"] == "<span class='git-page-authors git-authors'></span>"
    messages = [r.message for r in caplog.records if "not been committed" in r.message]
    assert messages == [
        f"[git-authors-plugin] {git_repo.root / 'docs' / 'ignored.md'} has not been committed yet. Lines are not counted"
    ]


@pytest.mark.parametrize("strict, level", [(True, logging.WARNING), (False, logging.INFO)])
def test_uncommitted_page_log_level(git_repo, run_plugin, caplog, strict, level):
    git_repo.write(".gitignore", "ignored.md\n")
    git_repo.commit("docs/ignored.md", "Hello\n")
    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        run_plugin(git_repo.root, strict=strict)
    assert [r.levelno for r in caplog.records if "not been committed" in r.message] == [level]


@pytest.mark.parametrize(
    "command, options, enabled",
    [
        ("build", {}, True),
        ("serve", {}, True),
        ("build", {"enabled": False}, False),
        ("serve", {"enabled": False}, False),
        ("build", {"enabled_on_serve": False}, True),
        ("serve", {"enabled_on_serve": False}, False),
    ],
)
def test_enabled_and_enabled_on_serve(git_repo, run_plugin, command, options, enabled):
    git_repo.commit("docs/page.md", TAGS)
    run = run_plugin(git_repo.root, command=command, **options)
    assert ("git_info" in run.pages["page.md"].context) == enabled
    assert (run.pages["page.md"].html == TAGS) != enabled
    if not enabled:
        # Disabled events leave everything untouched, without needing a page
        assert run.plugin.on_page_content(TAGS, page=None, config={}, files=None) == TAGS
        assert run.plugin.on_page_context({}, page=None, config={}, nav=None) == {}


def test_exclude(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "Hello\n")
    git_repo.commit("docs/folder/excluded.md", TAGS)
    run = run_plugin(git_repo.root, exclude=["folder/*"])
    assert "git_info" not in run.pages["folder/excluded.md"].context
    # Excluded pages are not blamed
    assert run.pages["page.md"].context["git_info"]["page_authors"][0]["contribution_all_pages"] == "100.0%"


@BUG
def test_exclude_blanks_tags(git_repo, run_plugin):
    git_repo.commit("docs/folder/excluded.md", TAGS)
    run = run_plugin(git_repo.root, exclude=["folder/*"])
    assert run.pages["folder/excluded.md"].html == " "


def test_no_repository(tmp_path, monkeypatch, run_plugin):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "page.md").write_text(TAGS)
    with pytest.raises(Exception, match="git"):
        run_plugin(tmp_path)

    run = run_plugin(tmp_path, fallback_to_empty=True)
    assert run.pages["page.md"].html == " "
    assert run.pages["page.md"].context == {}


def test_missing_docs_dir_uses_working_directory_repo(git_repo, make_plugin, mkdocs_config):
    """A docs_dir that does not exist (yet) falls back to the working directory's repo."""
    git_repo.commit("other/page.md", "Hello\n")
    config = mkdocs_config(git_repo.root)
    config["docs_dir"] = str(git_repo.root / "missing")
    plugin = make_plugin()
    plugin.on_config(config)
    file = File("page.md", src_dir=str(git_repo.root / "other"), dest_dir="site", use_directory_urls=True)
    plugin.on_files(Files([file]), config=config)
    context = plugin.on_page_context({}, page=Page(None, file, config), config=config, nav=None)
    assert context["git_info"]["page_authors"][0]["name"] == "Tim"


@pytest.mark.parametrize("strict, level", [(True, logging.WARNING), (False, logging.INFO)])
@pytest.mark.parametrize("monorepo", [False, True])
def test_docs_dir_outside_repository(git_repo, make_plugin, mkdocs_config, tmp_path_factory, caplog, strict, level, monorepo):
    git_repo.commit("docs/page.md", "Hello\n")
    config = mkdocs_config(git_repo.root)
    plugin = make_plugin(strict=strict)
    plugin.on_config(config)
    # mkdocs-monorepo-plugin moves docs_dir out of the repository
    config["docs_dir"] = str(tmp_path_factory.mktemp("monorepo_docs"))
    if monorepo:
        config.plugins["monorepo"] = BasePlugin()

    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        plugin.on_files(Files([]), config=config)

    records = [r for r in caplog.records if "git-authors-plugin" in r.message]
    assert [r.levelno for r in records] == [level]
    assert "is not inside the git repository" in records[0].message
    assert ("mkdocs-monorepo-plugin" in records[0].message) == monorepo
    file = File("page.md", src_dir=str(git_repo.root / "docs"), dest_dir="site", use_directory_urls=True)
    assert plugin.on_page_content(TAGS, page=Page(None, file, config), config=config, files=None) == " "


@pytest.mark.parametrize(
    "theme, show_contribution, override, hint",
    [
        ("material", True, False, True),
        ("material", True, True, False),
        ("material", False, False, False),
        ("mkdocs", True, False, False),
    ],
)
def test_material_show_contribution_hint(
    git_repo, make_plugin, mkdocs_config, caplog, theme, show_contribution, override, hint
):
    theme_config = {"name": theme}
    if override:
        git_repo.write("overrides/partials/source-file.html", "")
        theme_config["custom_dir"] = "overrides"
    config = mkdocs_config(git_repo.root, theme=theme_config)
    plugin = make_plugin(show_contribution=show_contribution)

    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        plugin.on_config(config)

    assert any("show_contribution" in r.message for r in caplog.records) == hint


@pytest.mark.parametrize("generated_by", [None, "some-plugin"])
def test_files_without_git_history(git_repo, run_plugin, make_generated_file, caplog, generated_by):
    """In-memory and generated files without a source file have no page authors."""
    git_repo.commit("docs/page.md", "Hello\n")
    git_repo.commit("docs/image.png", "")
    docs = str(git_repo.root / "docs")
    generated = make_generated_file("generated.md", TAGS, generated_by)
    files = Files(
        [
            File("page.md", src_dir=docs, dest_dir="site", use_directory_urls=True),
            File("image.png", src_dir=docs, dest_dir="site", use_directory_urls=True),
            generated,
        ]
    )
    with caplog.at_level(logging.DEBUG, logger="mkdocs.plugins"):
        run = run_plugin(git_repo.root, files=files)
    assert page_authors(run) == [("Tim", "tim@abc.com", 1)]
    generated_info = run.pages["generated.md"].context["git_info"]
    assert generated_info["page_authors"] == []
    # Without a page, site authors have their site-wide contribution
    assert generated_info["site_authors"][0] == {
        "name": "Tim",
        "email": "tim@abc.com",
        "last_datetime": None,
        "lines": 1,
        "lines_all_pages": 1,
        "contribution": "100.0%",
        "contribution_all_pages": "100.0%",
    }
    assert run.pages["generated.md"].context["git_page_authors"] == ""
    assert "generated.md is generated or in memory" in caplog.text


@pytest.mark.parametrize(
    "edit_path",
    ["../src/mod.py", "src/mod.py", "src/mod.py#L1", "src/mod.py?plain=1"],
    ids=["relative-to-docs-dir", "relative-to-repo-root", "with-fragment", "with-query"],
)
@pytest.mark.parametrize("via", ["edit_uri", "gen-files"])
def test_generated_page_uses_source_file_authors(git_repo, run_plugin, make_generated_file, edit_path, via):
    git_repo.commit("docs/index.md", "Home\n")
    git_repo.commit("src/mod.py", '"""A module."""\n', author="Source <source@abc.com>")
    files = Files([])
    for uri in ("reference/mod.md", "reference/again.md"):
        file = make_generated_file(uri, "{{ git_page_authors }}")
        if via == "edit_uri":
            file.edit_uri = edit_path
        files.append(file)
    if via == "gen-files":
        gen_files = BasePlugin()
        gen_files._edit_paths = {"reference/mod.md": edit_path, "reference/again.md": edit_path}
        run = run_plugin(git_repo.root, files=files, plugins={"gen-files": gen_files})
    else:
        run = run_plugin(git_repo.root, files=files)
    assert page_authors(run, "reference/mod.md") == [("Source", "source@abc.com", 1)]
    # Two pages generated from one source file count once towards the site
    assert run.pages["reference/again.md"].context["git_info"]["page_authors"][0]["lines_all_pages"] == 1


def test_serve_rebuilds_use_the_new_history(git_repo, run_plugin, make_plugin):
    plugin = make_plugin()
    git_repo.commit("docs/page.md", "one\n")
    assert page_authors(run_plugin(git_repo.root, plugin=plugin, command="serve")) == [("Tim", "tim@abc.com", 1)]
    git_repo.commit("docs/page.md", "two\n", author="John <john@abc.com>")
    git_repo.commit("docs/new.md", "new\n", author="John <john@abc.com>")
    run = run_plugin(git_repo.root, plugin=plugin, command="serve")
    assert page_authors(run) == [("John", "john@abc.com", 1), ("Tim", "tim@abc.com", 1)]
    assert run.pages["page.md"].context["git_info"]["page_authors"][0]["lines_all_pages"] == 2


def test_material_reads_show_email_address(make_plugin):
    """mkdocs-material reads this option to decide on mailto: links."""
    plugin = make_plugin(show_email_address=False)
    assert plugin.config.show_email_address is False


# Bugs


@BUG
def test_non_utf8_page(git_repo, run_plugin):
    git_repo.commit("docs/page.md", b"caf\xe9\n")
    assert page_authors(run_plugin(git_repo.root)) == [("Tim", "tim@abc.com", 1)]


@BUG
def test_quote_lines_are_kept(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "one\n'\n")
    run = run_plugin(git_repo.root, count_empty_lines=False)
    assert page_authors(run) == [("Tim", "tim@abc.com", 2)]


@BUG
@pytest.mark.parametrize(
    "trailer, expected",
    [
        ("co-authored-by: Jane <jane@abc.com>", [("Jane", "jane@abc.com", 1)]),
        ("Not-Co-authored-by: Jane <jane@abc.com>", []),
        ("Co-authored-by: Jane <jane@abc.com> and <john@abc.com>", []),
    ],
)
def test_co_author_trailer(git_repo, run_plugin, trailer, expected):
    git_repo.commit("docs/page.md", "one\n", author="Tim <tim@abc.com>", message=f"pair\n\n{trailer}")
    run = run_plugin(git_repo.root, add_co_authors=True)
    assert page_authors(run) == [*expected, ("Tim", "tim@abc.com", 1)]


@BUG
def test_co_author_of_ignored_author_at_most_100_percent(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "one\n", author="Jane <jane@abc.com>")
    git_repo.commit("docs/page.md", "two\n", author="Bot <bot@abc.com>", co_authors=("Jane <jane@abc.com>",))
    run = run_plugin(git_repo.root, add_co_authors=True, ignore_authors=["bot@abc.com"])
    assert run.pages["page.md"].context["git_info"]["page_authors"][0]["contribution"] == "100.0%"


@BUG
def test_missing_ignore_commits_file(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "one\n")
    with pytest.raises(Exception, match="ignore_commits"):
        run_plugin(git_repo.root, ignore_commits="missing.txt")


@BUG
def test_backslash_in_author_name(git_repo, run_plugin):
    git_repo.commit("docs/page.md", TAGS, author="Tim \\1 <tim@abc.com>")
    run = run_plugin(git_repo.root, show_email_address=False)
    assert "Tim \\1" in run.pages["page.md"].html


@BUG
def test_html_is_escaped(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "one\n", author="<b>Tim</b> <tim@abc.com>")
    context = run_plugin(git_repo.root).pages["page.md"].context
    assert "<b>" not in context["git_page_authors"] + context["git_site_authors"]
    assert context["git_info"]["page_authors"][0]["name"] == "<b>Tim</b>"


@BUG
@pytest.mark.parametrize("options", [{"sort_authors_by": "lines"}, {"authorship_threshold_percent": 101}])
def test_invalid_options(make_plugin, options):
    with pytest.raises(AssertionError):
        make_plugin(**options)


@BUG
def test_git_not_installed(git_repo, run_plugin, tmp_path_factory, monkeypatch):
    git_repo.commit("docs/page.md", TAGS)
    monkeypatch.setenv("PATH", str(tmp_path_factory.mktemp("empty_path")))
    run = run_plugin(git_repo.root, fallback_to_empty=True)
    assert run.pages["page.md"].html == " "


def test_is_inside_different_windows_drives(monkeypatch):
    import ntpath

    from mkdocs_git_authors_plugin import plugin as plugin_module

    monkeypatch.setattr(os, "path", ntpath)
    assert plugin_module._is_inside("C:\\docs", "C:\\")
    assert not plugin_module._is_inside("D:\\docs", "C:\\repo")
