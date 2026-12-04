"""The plugin's public contracts, driven through its events in build order."""

import logging

import pytest
from mkdocs.exceptions import PluginError
from mkdocs.plugins import BasePlugin
from mkdocs.structure.files import File, Files
from mkdocs.structure.pages import Page

from mkdocs_git_authors_plugin.plugin import GitAuthorsPlugin

TAGS = "{{ git_page_authors }} {{ git_site_authors }}"


def page_authors(run, uri="page.md"):
    return [
        (a["name"], a["email"], a["lines"])
        for a in run.pages[uri].context["git_info"]["page_authors"]
    ]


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
    john = {
        "name": "John",
        "email": "john@abc.com",
        "url": "mailto:john@abc.com",
        "avatar": None,
        "lines_all_pages": 1,
        "contribution_all_pages": "20.0%",
    }
    tim = {
        "name": "Tim",
        "email": "tim@abc.com",
        "url": "mailto:tim@abc.com",
        "avatar": None,
        "lines_all_pages": 3,
        "contribution_all_pages": "60.0%",
    }
    jane = {
        "name": "Jane",
        "email": "jane@abc.com",
        "url": "mailto:jane@abc.com",
        "avatar": None,
        "lines_all_pages": 1,
        "contribution_all_pages": "20.0%",
    }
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
        '<a href="mailto:john@abc.com">John</a>, <a href="mailto:tim@abc.com">Tim</a></span>'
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


def test_tags_in_page_content(two_pages, run_plugin):
    two_pages.commit(
        "docs/tags.md",
        "{{git_page_authors}} {{ GIT_SITE_AUTHORS  }} {{ git_authors }}\n",
    )
    run = run_plugin(two_pages.root)
    rendered = run.pages["tags.md"]
    assert rendered.html == (
        f"{rendered.context['git_page_authors']} {rendered.context['git_site_authors']} {{{{ git_authors }}}}\n"
    )


def test_page_meta(two_pages, run_plugin):
    """page.meta holds the page authors for other plugins and templates (#49, #60)."""
    run = run_plugin(two_pages.root)
    rendered = run.pages["a.md"]
    assert rendered.meta["git_authors"] == rendered.context["git_info"]["page_authors"]
    assert rendered.meta["git_authors_names"] == "John, Tim"

    run = run_plugin(two_pages.root, sort_authors_by="contribution")
    assert run.pages["a.md"].meta["git_authors_names"] == "Tim, John"


def test_page_meta_keeps_front_matter(two_pages, run_plugin):
    two_pages.commit("docs/a.md", "---\ngit_authors_names: Jane Doe\n---\n", mode="w")
    meta = run_plugin(two_pages.root).pages["a.md"].meta
    assert meta["git_authors_names"] == "Jane Doe"
    assert [a["name"] for a in meta["git_authors"]] == ["Tim"]


def test_on_page_markdown_priority():
    # Between mkdocs-material's meta plugin (50) and mkdocs-macros-plugin (0)
    assert GitAuthorsPlugin.on_page_markdown.mkdocs_priority == 25


def test_add_page_meta_false(two_pages, run_plugin):
    """mkdocs-macros-plugin turns page.meta keys into variables, which can clash."""
    run = run_plugin(two_pages.root, add_page_meta=False)
    assert run.pages["a.md"].meta == {}
    assert run.pages["a.md"].context["git_info"]["page_authors"]


def test_empty_page(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "")
    run = run_plugin(git_repo.root, show_contribution=True)
    rendered = run.pages["page.md"]
    assert rendered.context["git_info"]["page_authors"] == []
    assert (
        rendered.context["git_page_authors"]
        == "<span class='git-page-authors git-authors'></span>"
    )
    assert (
        rendered.context["git_site_authors"]
        == "\n<span class='git-authors'>\n    <ul>\n        \n    </ul>\n</span>\n    "
    )


def test_ignore_commits(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "line 1\nline 2\n", author="Tim <tim@abc.com>")
    sha = git_repo.commit(
        "docs/page.md", "line 1.1\nline 2.1\n", author="John <john@abc.com>", mode="w"
    )
    assert page_authors(run_plugin(git_repo.root)) == [("John", "john@abc.com", 2)]

    (git_repo.root / "ignored_commits.txt").write_text(sha + "\n")
    run = run_plugin(
        git_repo.root, ignore_commits=str(git_repo.root / "ignored_commits.txt")
    )
    assert page_authors(run) == [("Tim", "tim@abc.com", 2)]


def test_copy_detection(git_repo, run_plugin):
    """Lines copied from another file are attributed to their original authors."""

    def lines(name):
        # Copy detection ignores short blocks, so use long lines
        return "".join(
            f"{name} wrote this fairly long line of documentation text number {i}\n"
            for i in range(6)
        )

    git_repo.commit("big.md", lines("Alice"), author="Alice <alice@abc.com>")
    git_repo.commit("big.md", lines("Bob") + lines("Erin"), author="Bob <bob@abc.com>")
    content = (git_repo.root / "big.md").read_text().splitlines(keepends=True)
    (git_repo.root / "big.md").unlink()
    for i in range(3):
        git_repo.write(f"docs/part{i}.md", "".join(content[i * 6 : i * 6 + 6]))
    git_repo.commit(author="Carol <carol@abc.com>", message="split")
    git_repo.commit(
        "docs/copy.md",
        (git_repo.root / "docs/part2.md").read_text(),
        author="Dave <dave@abc.com>",
    )

    def authors(uri, copy_detection):
        return [
            a[0]
            for a in page_authors(
                run_plugin(git_repo.root, copy_detection=copy_detection), uri
            )
        ]

    assert authors("part1.md", 0) == ["Carol"]
    assert authors("part1.md", 1) == ["Bob"]
    assert authors("copy.md", 1) == ["Dave"]
    assert authors("copy.md", 2) == ["Bob"]
    assert authors("copy.md", 3) == ["Bob"]

    # Copy an untouched page into an existing page
    git_repo.commit(
        "docs/part0.md",
        (git_repo.root / "docs/part1.md").read_text(),
        author="Frank <frank@abc.com>",
    )
    assert authors("part0.md", 2) == ["Alice", "Frank"]
    assert authors("part0.md", 3) == ["Alice", "Bob"]


def test_mailmap(git_repo, run_plugin):
    """git blame applies .mailmap, so ignore_authors needs the canonical email."""
    git_repo.commit("docs/page.md", "one\n", author="Tim <tim@old.com>")
    git_repo.commit("docs/page.md", "two\n", author="Tim Vink <tim@new.com>")
    git_repo.write(".mailmap", "Tim Vink <tim@new.com> <tim@old.com>\n")

    assert page_authors(run_plugin(git_repo.root)) == [("Tim Vink", "tim@new.com", 2)]
    assert page_authors(run_plugin(git_repo.root, ignore_authors=["tim@old.com"])) == [
        ("Tim Vink", "tim@new.com", 2)
    ]
    assert page_authors(run_plugin(git_repo.root, ignore_authors=["tim@new.com"])) == []


def test_unicode_and_spaces_in_path_and_name(git_repo, run_plugin):
    git_repo.commit(
        "docs/sub dir/pägé wïth spaces ✓.md",
        "Hello\nWörld\n",
        author="Jöhn Dœ <john@abc.com>",
    )
    run = run_plugin(git_repo.root)
    assert page_authors(run, "sub dir/pägé wïth spaces ✓.md") == [
        ("Jöhn Dœ", "john@abc.com", 2)
    ]


def test_uncommitted_lines(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "one\ntwo\n")
    git_repo.write("docs/page.md", "three\n", mode="a")
    run = run_plugin(git_repo.root)
    assert page_authors(run) == [
        ("Not Committed Yet", "not.committed.yet", 1),
        ("Tim", "tim@abc.com", 2),
    ]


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
    assert page_authors(run, "untracked.md") == [
        ("Not Committed Yet", "not.committed.yet", 1)
    ]
    assert page_authors(run, "ignored.md") == []
    assert (
        run.pages["ignored.md"].context["git_page_authors"]
        == "<span class='git-page-authors git-authors'></span>"
    )
    messages = [r.message for r in caplog.records if "not been committed" in r.message]
    assert messages == [
        f"[git-authors-plugin] {git_repo.root / 'docs' / 'ignored.md'} has not been committed yet. Lines are not counted"
    ]


@pytest.mark.parametrize(
    "strict, level", [(True, logging.WARNING), (False, logging.INFO)]
)
def test_uncommitted_page_log_level(git_repo, run_plugin, caplog, strict, level):
    git_repo.write(".gitignore", "ignored.md\n")
    git_repo.commit("docs/ignored.md", "Hello\n")
    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        run_plugin(git_repo.root, strict=strict)
    assert [r.levelno for r in caplog.records if "not been committed" in r.message] == [
        level
    ]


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
    assert ("git_authors" in run.pages["page.md"].meta) == enabled
    assert (run.pages["page.md"].html == TAGS) != enabled
    if not enabled:
        # Disabled events leave everything untouched, without needing a page
        assert (
            run.plugin.on_page_markdown(TAGS, page=None, config={}, files=None) == TAGS
        )
        assert (
            run.plugin.on_page_content(TAGS, page=None, config={}, files=None) == TAGS
        )
        assert run.plugin.on_page_context({}, page=None, config={}, nav=None) == {}


def test_exclude(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "Hello\n")
    git_repo.commit("docs/folder/excluded.md", TAGS, author="John <john@abc.com>")
    run = run_plugin(git_repo.root, exclude=["folder/*"])
    # Excluded pages keep the literal tags, so the docs can show them
    assert run.pages["folder/excluded.md"].html == TAGS
    assert run.pages["folder/excluded.md"].context == {}
    assert run.pages["folder/excluded.md"].meta == {}
    # Excluded pages are not blamed
    assert site_authors(run) == ["Tim"]


def test_missing_docs_dir_uses_working_directory_repo(
    git_repo, make_plugin, mkdocs_config
):
    """A docs_dir that does not exist (yet) falls back to the working directory's repo."""
    git_repo.commit("other/page.md", "Hello\n")
    config = mkdocs_config(git_repo.root)
    config["docs_dir"] = str(git_repo.root / "missing")
    plugin = make_plugin()
    plugin.on_config(config)
    file = File(
        "page.md",
        src_dir=str(git_repo.root / "other"),
        dest_dir="site",
        use_directory_urls=True,
    )
    plugin.on_nav(None, config=config, files=Files([file]))
    context = plugin.on_page_context(
        {}, page=Page(None, file, config), config=config, nav=None
    )
    assert context["git_info"]["page_authors"][0]["name"] == "Tim"


@pytest.mark.parametrize(
    "strict, level", [(True, logging.WARNING), (False, logging.INFO)]
)
@pytest.mark.parametrize("monorepo", [False, True])
def test_docs_dir_outside_repository(
    git_repo,
    make_plugin,
    mkdocs_config,
    tmp_path_factory,
    caplog,
    strict,
    level,
    monorepo,
):
    git_repo.commit("docs/page.md", "Hello\n")
    config = mkdocs_config(git_repo.root)
    plugin = make_plugin(strict=strict)
    plugin.on_config(config)
    # mkdocs-monorepo-plugin moves docs_dir out of the repository
    config["docs_dir"] = str(tmp_path_factory.mktemp("monorepo_docs"))
    if monorepo:
        config.plugins["monorepo"] = BasePlugin()

    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        plugin.on_nav(None, config=config, files=Files([]))

    records = [r for r in caplog.records if "git-authors-plugin" in r.message]
    assert [r.levelno for r in records] == [level]
    assert "is not inside the git repository" in records[0].message
    assert ("mkdocs-monorepo-plugin" in records[0].message) == monorepo
    file = File(
        "page.md",
        src_dir=str(git_repo.root / "docs"),
        dest_dir="site",
        use_directory_urls=True,
    )
    assert (
        plugin.on_page_content(
            TAGS, page=Page(None, file, config), config=config, files=None
        )
        == " "
    )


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
    git_repo,
    make_plugin,
    mkdocs_config,
    caplog,
    theme,
    show_contribution,
    override,
    hint,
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
def test_files_without_git_history(
    git_repo, run_plugin, make_generated_file, caplog, generated_by
):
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
        "url": "mailto:tim@abc.com",
        "avatar": None,
    }
    assert run.pages["generated.md"].context["git_page_authors"] == ""
    assert run.pages["generated.md"].meta == {
        "git_authors": [],
        "git_authors_names": "",
    }
    assert "generated.md is generated or in memory" in caplog.text


@pytest.mark.parametrize(
    "edit_path",
    ["../src/mod.py", "src/mod.py", "src/mod.py#L1", "src/mod.py?plain=1"],
    ids=[
        "relative-to-docs-dir",
        "relative-to-repo-root",
        "with-fragment",
        "with-query",
    ],
)
@pytest.mark.parametrize("via", ["edit_uri", "gen-files"])
def test_generated_page_uses_source_file_authors(
    git_repo, run_plugin, make_generated_file, edit_path, via
):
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
        gen_files._edit_paths = {
            "reference/mod.md": edit_path,
            "reference/again.md": edit_path,
        }
        run = run_plugin(git_repo.root, files=files, plugins={"gen-files": gen_files})
    else:
        run = run_plugin(git_repo.root, files=files)
    assert page_authors(run, "reference/mod.md") == [("Source", "source@abc.com", 1)]
    # Two pages generated from one source file count once towards the site
    assert (
        run.pages["reference/again.md"].context["git_info"]["page_authors"][0][
            "lines_all_pages"
        ]
        == 1
    )


def test_serve_rebuilds_use_the_new_history(git_repo, run_plugin, make_plugin):
    plugin = make_plugin()
    git_repo.commit("docs/page.md", "one\n")
    assert page_authors(run_plugin(git_repo.root, plugin=plugin, command="serve")) == [
        ("Tim", "tim@abc.com", 1)
    ]
    git_repo.commit("docs/page.md", "two\n", author="John <john@abc.com>")
    git_repo.commit("docs/new.md", "new\n", author="John <john@abc.com>")
    run = run_plugin(git_repo.root, plugin=plugin, command="serve")
    assert page_authors(run) == [("John", "john@abc.com", 1), ("Tim", "tim@abc.com", 1)]
    assert (
        run.pages["page.md"].context["git_info"]["page_authors"][0]["lines_all_pages"]
        == 2
    )


def test_options_and_defaults(make_plugin):
    # mkdocs-material reads config.show_email_address to decide on mailto: links
    assert dict(make_plugin().config) == {
        "show_contribution": False,
        "show_line_count": False,
        "show_email_address": True,
        "add_co_authors": False,
        "add_page_meta": True,
        "href": "mailto:{email}",
        "count_empty_lines": True,
        "fallback_to_empty": False,
        "exclude": [],
        "ignore_commits": "",
        "authors_file": "",
        "ignore_authors": [],
        "copy_detection": 0,
        "enabled": True,
        "enabled_on_serve": True,
        "sort_authors_by": "name",
        "authorship_threshold_percent": 0,
        "strict": True,
        "enable_parallel_processing": True,
    }
    assert make_plugin(show_email_address=False).config.show_email_address is False


def test_on_nav_runs_after_plugins_that_change_files():
    assert GitAuthorsPlugin.on_nav.mkdocs_priority == -50


def test_non_utf8_source_file(git_repo, run_plugin, make_generated_file):
    git_repo.commit("src/mod.py", b"caf\xe9\n")
    file = make_generated_file("mod.md", "")
    file.edit_uri = "src/mod.py"
    assert page_authors(run_plugin(git_repo.root, files=Files([file])), "mod.md") == [
        ("Tim", "tim@abc.com", 1)
    ]


def test_counting_and_ranking_options(git_repo, run_plugin):
    git_repo.commit("docs/page.md", "one\n\n", author="Tim <tim@abc.com>")
    git_repo.commit(
        "docs/page.md",
        "two\nthree\n",
        author="Bot <bot@abc.com>",
        co_authors=("Jane <jane@abc.com>",),
    )
    git_repo.commit("docs/page.md", "four\n", author="John <john@abc.com>")
    assert page_authors(run_plugin(git_repo.root)) == [
        ("Bot", "bot@abc.com", 2),
        ("John", "john@abc.com", 1),
        ("Tim", "tim@abc.com", 2),
    ]

    options = {
        "add_co_authors": True,
        "ignore_authors": ["BOT@abc.com"],
        "count_empty_lines": False,
    }
    run = run_plugin(git_repo.root, sort_authors_by="contribution", **options)
    assert page_authors(run) == [
        ("Jane", "jane@abc.com", 2),
        ("Tim", "tim@abc.com", 1),
        ("John", "john@abc.com", 1),
    ]
    run = run_plugin(git_repo.root, authorship_threshold_percent=26, **options)
    assert page_authors(run) == [("Jane", "jane@abc.com", 2)]
    assert site_authors(run) == ["Jane"]


@pytest.mark.parametrize("location", ["relative", "absolute"])
def test_ignore_commits_path(git_repo, run_plugin, location):
    """A relative ignore_commits path is relative to mkdocs.yml."""
    git_repo.commit("site/docs/page.md", "line 1\nline 2\n", author="Tim <tim@abc.com>")
    sha = git_repo.commit(
        "site/docs/page.md",
        "line 1.1\nline 2.1\n",
        author="John <john@abc.com>",
        mode="w",
    )
    ignore_revs = git_repo.write("site/.git-blame-ignore-revs", sha + "\n")
    path = ".git-blame-ignore-revs" if location == "relative" else str(ignore_revs)
    run = run_plugin(git_repo.root / "site", ignore_commits=path)
    assert page_authors(run) == [("Tim", "tim@abc.com", 2)]


def test_missing_ignore_commits_file(git_repo, run_plugin):
    with pytest.raises(
        PluginError, match="ignore_commits file '.*missing.txt' does not exist"
    ):
        run_plugin(git_repo.root, ignore_commits="missing.txt")


@pytest.mark.parametrize(
    "strict, level", [(True, logging.WARNING), (False, logging.INFO)]
)
@pytest.mark.parametrize("cause", ["no repository", "git not installed"])
def test_no_git_history(
    tmp_path,
    tmp_path_factory,
    monkeypatch,
    init_repo,
    run_plugin,
    caplog,
    cause,
    strict,
    level,
):
    """Without git history the build fails, unless fallback_to_empty is set."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "page.md").write_text(TAGS)
    (tmp_path / "docs" / "excluded.md").write_text(TAGS)
    if cause == "git not installed":
        init_repo(tmp_path)
        monkeypatch.setenv("PATH", str(tmp_path_factory.mktemp("empty_path")))

    with pytest.raises(PluginError, match="git"):
        run_plugin(tmp_path)

    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        run = run_plugin(
            tmp_path,
            fallback_to_empty=True,
            strict=strict,
            exclude=["excluded.md"],
            # A source export may lack the file, as it is not blamed anyway
            ignore_commits="missing.txt",
        )
    assert run.pages["page.md"].html == " "
    assert run.pages["page.md"].context == {}
    # Empty values, so templates need not check for the keys
    assert run.pages["page.md"].meta == {"git_authors": [], "git_authors_names": ""}
    assert run.pages["excluded.md"].html == TAGS
    assert run.pages["excluded.md"].meta == {}
    assert [
        r.levelno for r in caplog.records if "Falling back to empty" in r.message
    ] == [level]


@pytest.mark.parametrize(
    "options, error",
    [
        ({"sort_authors_by": "lines"}, "Expected one of: ('name', 'contribution')"),
        (
            {"authorship_threshold_percent": 101},
            "Expected a percentage between 0 and 100, got 101",
        ),
        (
            {"authorship_threshold_percent": -1},
            "Expected a percentage between 0 and 100, got -1",
        ),
        ({"authorship_threshold_percent": "10"}, "Expected type"),
    ],
)
def test_invalid_options(options, error):
    errors, _ = GitAuthorsPlugin().load_config(options)
    assert len(errors) == 1
    assert error in str(errors[0][1])


def test_pages_added_or_replaced_by_other_plugins(
    git_repo, run_plugin, make_generated_file
):
    """
    Pages that another plugin adds or replaces get the authors of their own
    source, and removed pages do not count towards the site.
    """
    git_repo.commit("docs/page.md", "Hello\n", author="Tim <tim@abc.com>")
    git_repo.commit("src/mod.py", "a\nb\n", author="Source <source@abc.com>")
    git_repo.commit("src/other.py", "c\n", author="Source <source@abc.com>")

    def other_on_files(files):
        files.remove(files.get_file_from_path("page.md"))
        for uri, source in [("page.md", "src/mod.py"), ("added.md", "src/other.py")]:
            file = make_generated_file(uri, "")
            file.edit_uri = source
            files.append(file)

    run = run_plugin(git_repo.root, other_on_files=other_on_files)
    assert page_authors(run, "page.md") == [("Source", "source@abc.com", 2)]
    assert page_authors(run, "added.md") == [("Source", "source@abc.com", 1)]
    assert site_authors(run) == ["Source"]
    # All page events see the same site totals
    for rendered in run.pages.values():
        assert (
            rendered.meta["git_authors"] == rendered.context["git_info"]["page_authors"]
        )
        assert rendered.meta["git_authors"][0]["lines_all_pages"] == 3


def test_co_authored_commit_order(git_repo, run_plugin):
    """Co-authors are seen before the commit author, but credited after them."""
    git_repo.commit(
        "docs/page.md",
        "one\n",
        author="Tim <tim@abc.com>",
        co_authors=("Jane <jane@abc.com>",),
    )
    run = run_plugin(git_repo.root, add_co_authors=True, sort_authors_by="contribution")
    assert site_authors(run) == ["Jane", "Tim"]
    assert [a[0] for a in page_authors(run)] == ["Tim", "Jane"]
