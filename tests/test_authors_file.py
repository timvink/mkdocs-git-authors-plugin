"""The authors_file option: names, links and avatars per email address."""

import re
from pathlib import Path

import pytest
from mkdocs.exceptions import PluginError

from mkdocs_git_authors_plugin.authors_file import load_authors_file

USAGE_DOCS = Path(__file__).parents[1] / "docs" / "usage.md"
AUTHORS = """
TIM@abc.com:
  name: Tim Vink
  url: https://github.com/tim
  avatar: https://github.com/tim.png
jane@abc.com:
  name: Jane <&>
  url: https://x/?a=1&b="2"
"""


def test_load(tmp_path):
    path = tmp_path / "authors.yml"
    path.write_text(AUTHORS)
    assert load_authors_file(path) == {
        "tim@abc.com": {
            "name": "Tim Vink",
            "url": "https://github.com/tim",
            "avatar": "https://github.com/tim.png",
        },
        "jane@abc.com": {"name": "Jane <&>", "url": 'https://x/?a=1&b="2"'},
    }
    # Merge keys work; the explicit key wins
    path.write_text(
        "base: &base {url: https://x}\n"
        "a@b.c: {<<: *base, name: A}\n"
        "c@d.e: {<<: *base, url: https://y}\n"
    )
    assert load_authors_file(path) == {
        "base": {"url": "https://x"},
        "a@b.c": {"url": "https://x", "name": "A"},
        "c@d.e": {"url": "https://y"},
    }
    path.write_text("# No authors yet\n")
    assert load_authors_file(path) == {}


@pytest.mark.parametrize(
    "content, error",
    [
        ("a: [", "is not valid YAML"),
        ("- a@b.c", "must map email addresses to authors"),
        ("1: {name: A}", "has a key 1 that is not an email address"),
        ("a@b.c: A", "must map 'a@b.c' to name, url, avatar or some of them"),
        (
            "a@b.c: {name: A, avatar_url: x, 1: y}",
            "has unknown keys for 'a@b.c': 1, avatar_url. Expected name, url, avatar.",
        ),
        ("a@b.c: {name: yes}", "must have a non-empty string as 'name' of 'a@b.c'"),
        ("a@b.c: {url: ''}", "must have a non-empty string as 'url' of 'a@b.c'"),
        ("a@b.c: {name: A}\na@b.c: {url: x}", "duplicate key 'a@b.c'"),
        ("a@b.c: {name: A}\nA@B.C: {name: B}", "duplicate key 'A@B.C' (keys ignore"),
        ("a@b.c: {name: A, name: B}", "duplicate key 'name'"),
    ],
)
def test_invalid_file(tmp_path, content, error):
    path = tmp_path / "authors.yml"
    path.write_text(content)
    with pytest.raises(PluginError) as e:
        load_authors_file(path)
    assert str(e.value).startswith(f"[git-authors-plugin] The authors_file '{path}' ")
    assert error in str(e.value)


def test_symlinked_mkdocs_yml(git_repo, write_mkdocs_yml, build):
    """Like docs_dir, authors_file is relative to the symlink, not to its target."""
    git_repo.commit("site/docs/index.md", "{{ git_page_authors }}\n")
    git_repo.write("site/authors.yml", "tim@abc.com: {name: Tim Vink}")
    (git_repo.root / "shared").mkdir()
    shared = write_mkdocs_yml(
        git_repo.root / "shared",
        plugins=[{"git-authors": {"authors_file": "authors.yml"}}],
    )
    (git_repo.root / "site" / "mkdocs.yml").symlink_to(shared)
    site, _ = build(git_repo.root / "site" / "mkdocs.yml")
    assert "Tim Vink" in (site / "index.html").read_text()


def test_serve_watches_files(git_repo, run_plugin, mkdocs_config):
    git_repo.write("ignore-revs", "")
    git_repo.write("authors.yml", "")
    git_repo.commit("docs/page.md", "1\n")

    class Server:
        def __init__(self):
            self.watched = []

        def watch(self, path):
            self.watched.append(path)

    for options, expected in [
        ({}, []),
        (
            {"ignore_commits": "ignore-revs", "authors_file": "authors.yml"},
            [str(git_repo.root / "ignore-revs"), str(git_repo.root / "authors.yml")],
        ),
    ]:
        plugin = run_plugin(git_repo.root, command="serve", **options).plugin
        server = Server()
        config = mkdocs_config(git_repo.root)
        assert plugin.on_serve(server, config=config, builder=None) is server
        assert server.watched == expected


def test_missing_file(git_repo, run_plugin):
    with pytest.raises(
        PluginError, match=r"The authors_file '.*missing\.yml' does not exist\."
    ):
        run_plugin(git_repo.root, authors_file="missing.yml")


@pytest.fixture
def repo(git_repo):
    """Authors without a profile (John), with an avatar (Tim) and with special characters (Jane)."""
    git_repo.write("site/authors.yml", AUTHORS)
    git_repo.commit("site/docs/page.md", "1\n2\n3\n", author="Tim <Tim@ABC.com>")
    git_repo.commit("site/docs/page.md", "4\n", author="John <john@abc.com>")
    git_repo.commit("site/docs/page.md", "5\n", author="Jane <jane@abc.com>")
    return git_repo


def test_git_info(repo, run_plugin):
    run = run_plugin(repo.root / "site", authors_file="authors.yml")
    info = run.pages["page.md"].context["git_info"]
    # The file's name also sets the sort order
    assert [
        (a["name"], a["email"], a["url"], a["avatar"]) for a in info["page_authors"]
    ] == [
        ("Jane <&>", "jane@abc.com", 'https://x/?a=1&b="2"', None),
        ("John", "john@abc.com", "mailto:john@abc.com", None),
        (
            "Tim Vink",
            "tim@abc.com",
            "https://github.com/tim",
            "https://github.com/tim.png",
        ),
    ]
    assert info["site_authors"] == info["page_authors"]


@pytest.mark.parametrize(
    "options, john",
    [
        ({}, '<a href="https://x/john@abc.com/John">John</a>'),
        ({"show_email_address": False}, "John"),
    ],
)
def test_html(repo, run_plugin, options, john):
    """The file's url replaces href, also without show_email_address; names are escaped."""
    run = run_plugin(
        repo.root / "site",
        authors_file="authors.yml",
        href="https://x/{email}/{name}",
        **options,
    )
    links = [
        '<a href="https://x/?a=1&amp;b=&quot;2&quot;">Jane &lt;&amp;&gt;</a>',
        john,
        '<a href="https://github.com/tim">Tim Vink</a>',
    ]
    context = run.pages["page.md"].context
    assert context["git_page_authors"] == (
        f"<span class='git-page-authors git-authors'>{', '.join(links)}</span>"
    )
    for link in links:
        assert f"<li>{link}</li>" in context["git_site_authors"]
    jane = context["git_info"]["page_authors"][0]
    assert jane["url"] == 'https://x/?a=1&b="2"'


def test_href_gets_the_files_name(git_repo, run_plugin):
    git_repo.write("authors.yml", "tim@abc.com: {name: Tim Vink}")
    git_repo.commit("docs/page.md", "1\n", author="Tim <tim@abc.com>")
    run = run_plugin(git_repo.root, authors_file="authors.yml", href="/{name}")
    assert run.pages["page.md"].context["git_info"]["page_authors"][0]["url"] == (
        "/Tim Vink"
    )


def test_no_matching_emails_changes_nothing(repo, run_plugin):
    repo.write("site/other.yml", "someone@else.com: {name: Someone}")
    unset = run_plugin(repo.root / "site").pages["page.md"]
    other = run_plugin(repo.root / "site", authors_file="other.yml").pages["page.md"]
    assert other.context == unset.context


def test_pages_added_after_on_files(repo, run_plugin, make_generated_file):
    def later_on_files(files):
        file = make_generated_file("added.md", "")
        file.edit_uri = "site/docs/page.md"
        files.append(file)

    run = run_plugin(
        repo.root / "site", authors_file="authors.yml", later_on_files=later_on_files
    )
    names = [
        a["name"] for a in run.pages["added.md"].context["git_info"]["page_authors"]
    ]
    assert names == ["Jane <&>", "John", "Tim Vink"]


def test_material_build(repo, write_mkdocs_yml, build):
    """The source-file.html override from the docs shows avatars and links."""
    template = re.search(
        r"```html\n(\{% if git_info %\}\n  <aside.*?)```",
        USAGE_DOCS.read_text(),
        re.DOTALL,
    )[1]
    repo.write("site/overrides/partials/source-file.html", template)
    repo.commit(
        "site/docs/tags.md", "{{ git_page_authors }}\n", author="Tim <tim@abc.com>"
    )
    config = write_mkdocs_yml(
        repo.root / "site",
        theme={"name": "material", "custom_dir": "overrides"},
        plugins=[{"git-authors": {"authors_file": "authors.yml"}}],
    )
    site, _ = build(config)

    tags = (site / "tags" / "index.html").read_text()
    assert (
        "<span class='git-page-authors git-authors'>"
        '<a href="https://github.com/tim">Tim Vink</a></span>'
    ) in tags
    page = (site / "page" / "index.html").read_text()
    assert re.search(
        r'<a href="https://github.com/tim" class="md-author" title="Tim Vink">\s*'
        r'<img src="https://github.com/tim.png" alt="Tim Vink">',
        page,
    )
    assert '<a href="https://x/?a=1&amp;b=&#34;2&#34;">Jane &lt;&amp;&gt;</a>' in page
