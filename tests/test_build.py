"""End-to-end `mkdocs build` runs with other themes and plugins."""

import shutil
from pathlib import Path

import pytest


def test_default_build(fixture_site, write_mkdocs_yml, build):
    config = write_mkdocs_yml(
        fixture_site.root, plugins=["search", {"git-authors": {"add_co_authors": True}}]
    )
    site, _ = build(config)

    index = (site / "index.html").read_text()
    assert (
        "<span class='git-page-authors git-authors'><a href=\"mailto:vinktim@gmail.com\">Tim Vink</a></span>"
        in index
    )
    for name, email in [
        ("Jane Doe", "jane@abc.com"),
        ("John Doe", "jdoe@john.com"),
        ("Tim Vink", "vinktim@gmail.com"),
    ]:
        assert f'<li><a href="mailto:{email}">{name}</a></li>' in index
    assert "John Doe" in (site / "page_with_co_authors" / "index.html").read_text()


def test_material_build(fixture_site, write_mkdocs_yml, build):
    """mkdocs-material renders git_info itself, next to git-revision-date-localized."""
    config = write_mkdocs_yml(
        fixture_site.root,
        theme={"name": "material", "language": "nl"},
        plugins=[
            "search",
            {
                "git-authors": {
                    "show_contribution": True,
                    "show_line_count": True,
                    "count_empty_lines": False,
                }
            },
            "git-revision-date-localized",
        ],
    )
    site, _ = build(config)

    # The tag, with the contribution material's own template leaves out
    assert "Jane Doe</a> (" in (site / "page_with_tag" / "index.html").read_text()
    # A page without tags, where only material's template shows the authors
    page = (site / "page_without_tag" / "index.html").read_text()
    assert 'href="mailto:vinktim@gmail.com">Tim Vink</a>' in page
    assert "md-source-file" in page


@pytest.mark.parametrize(
    "plugins", [["git-authors", "macros"], ["macros", "git-authors"]]
)
def test_macros_build(fixture_site, write_mkdocs_yml, build, plugins):
    """mkdocs-macros-plugin renders Jinja in pages too, including page.meta (#60)."""
    fixture_site.commit(
        "docs/page_without_tag.md",
        "Authors: {{ page.meta.git_authors_names }}\n",
        author="Jane Doe <jane@abc.com>",
    )
    config = write_mkdocs_yml(fixture_site.root, plugins=["search", *plugins])
    site, _ = build(config)
    assert "git-page-authors" in (site / "index.html").read_text()
    page = (site / "page_without_tag" / "index.html").read_text()
    assert "Authors: Jane Doe, Tim Vink" in page


def test_macros_variable_without_page_meta(fixture_site, write_mkdocs_yml, build):
    """With add_page_meta off, the page.meta keys do not shadow macros variables."""
    fixture_site.commit(
        "docs/page_without_tag.md", "Authors: {{ git_authors_names }}\n"
    )
    config = write_mkdocs_yml(
        fixture_site.root,
        extra={"git_authors_names": "From extra"},
        plugins=[{"git-authors": {"add_page_meta": False}}, "macros"],
    )
    site, _ = build(config)
    page = (site / "page_without_tag" / "index.html").read_text()
    assert "Authors: From extra" in page


def write_meta_tag_override(repo):
    repo.write(
        "overrides/main.html",
        '{% extends "base.html" %}\n'
        "{% block extrahead %}"
        # mkdocs-material renders 404.html without a page
        "{% if page and page.meta.git_authors_names %}"
        '<meta name="author" content="{{ page.meta.git_authors_names | e }}">'
        "{% endif %}{% endblock %}\n",
    )


def test_page_meta_in_template(fixture_site, write_mkdocs_yml, build):
    """A theme override can use page.meta.git_authors_names, e.g. in a meta tag (#49)."""
    write_meta_tag_override(fixture_site)
    config = write_mkdocs_yml(
        fixture_site.root,
        theme={"name": "mkdocs", "custom_dir": "overrides"},
        plugins=["git-authors"],
    )
    site, _ = build(config)
    page = (site / "page_with_tag" / "index.html").read_text()
    assert '<meta name="author" content="Jane Doe, Tim Vink">' in page


@pytest.mark.parametrize(
    "plugins", [["material/meta", "git-authors"], ["git-authors", "material/meta"]]
)
def test_material_meta_file_is_kept(fixture_site, write_mkdocs_yml, build, plugins):
    """Values from mkdocs-material's .meta.yml files win, whatever the plugin order."""
    write_meta_tag_override(fixture_site)
    fixture_site.write("docs/.meta.yml", "git_authors_names: Docs Team\n")
    config = write_mkdocs_yml(
        fixture_site.root,
        theme={"name": "material", "custom_dir": "overrides"},
        plugins=plugins,
    )
    site, _ = build(config)
    page = (site / "page_with_tag" / "index.html").read_text()
    assert '<meta name="author" content="Docs Team">' in page


def test_mkapi_build(fixture_site, write_mkdocs_yml, build):
    config = write_mkdocs_yml(
        fixture_site.root,
        nav=[{"Home": "index.md"}, {"API": "$api:src/mkdocs_git_authors_plugin.*"}],
        plugins=["search", "mkapi", "git-authors"],
    )
    site, output = build(config)
    api_page = site / "api" / "mkdocs_git_authors_plugin" / "plugin" / "index.html"
    assert "GitAuthorsPlugin" in api_page.read_text()
    assert "has not been committed yet" not in output


def test_gen_files_build(git_repo, write_mkdocs_yml, build):
    """Generated pages get the authors of their edit path, without warnings for excluded pages (#75)."""
    git_repo.commit("docs/index.md", "# Home\n")
    git_repo.commit(
        "src/mod.py", '"""A module."""\n', author="Source Author <source@abc.com>"
    )
    git_repo.write(
        "gen_pages.py",
        "import mkdocs_gen_files\n"
        "for name in ['mod', 'generated']:\n"
        "    with mkdocs_gen_files.open(f'reference/{name}.md', 'w') as f:\n"
        "        f.write('{{ git_page_authors }}')\n"
        "mkdocs_gen_files.set_edit_path('reference/mod.md', '../src/mod.py')\n",
    )
    # Ignored by git, so it would log "has not been committed yet"
    git_repo.write(".gitignore", "manually_created.md\n")
    git_repo.write("docs/manually_created.md", "Not committed\n")
    config = write_mkdocs_yml(
        git_repo.root,
        plugins=[
            {"gen-files": {"scripts": ["gen_pages.py"]}},
            {"git-authors": {"exclude": ["manually_created.md"]}},
        ],
    )
    site, output = build(config)

    assert "has not been committed yet" not in output
    assert "Source Author" in (site / "reference" / "mod" / "index.html").read_text()
    generated = (site / "reference" / "generated" / "index.html").read_text()
    assert "git_page_authors" not in generated and "git-page-authors" not in generated


def test_relative_config_file_with_ignore_commits(
    tmp_path, monkeypatch, init_repo, write_mkdocs_yml, build
):
    """`mkdocs build -f project/mkdocs.yml` from outside the repository."""
    repo = init_repo(tmp_path / "project")
    repo.commit("docs/index.md", "one\ntwo\n{{ git_page_authors }}\n")
    sha = repo.commit(
        "docs/index.md",
        "one.1\ntwo.1\n{{ git_page_authors }}\n",
        author="Bot <bot@abc.com>",
        mode="w",
    )
    repo.write(".ignore-revs", sha + "\n")
    write_mkdocs_yml(
        repo.root, plugins=[{"git-authors": {"ignore_commits": ".ignore-revs"}}]
    )
    monkeypatch.chdir(tmp_path)

    site, output = build(Path("project/mkdocs.yml"))

    assert "has not been committed yet" not in output
    index = (site / "index.html").read_text()
    assert "Tim" in index and "Bot" not in index


@pytest.mark.parametrize("outer_repo", [False, True])
def test_repository_inside_docs_dir(
    tmp_path, monkeypatch, init_repo, build, outer_repo
):
    """The repository may live inside docs_dir, optionally nested in another repository (#43)."""
    project = tmp_path / "project"
    shutil.copytree(Path(__file__).parent / "custom_docs_dir", project)
    init_repo(project / "documentation").commit(author="Docs Author <docs@abc.com>")
    if outer_repo:
        init_repo(project).commit()
    (project / "documentation" / "new_page.md").write_text(
        "Page authors: {{ git_page_authors }}\n"
    )
    monkeypatch.chdir(project)

    site, _ = build(project / "mkdocs.yml")

    assert (
        '<a href="mailto:docs@abc.com">Docs Author</a>'
        in (site / "index.html").read_text()
    )
    assert "Not Committed Yet" in (site / "new_page" / "index.html").read_text()


def test_repository_without_commits(git_repo, write_mkdocs_yml, build):
    git_repo.write("website/docs/index.md", "{{ git_page_authors }}\n")
    config = write_mkdocs_yml(
        git_repo.root / "website",
        plugins=[{"git-authors": {"show_contribution": True}}],
    )
    site, _ = build(config)
    assert "Not Committed Yet" in (site / "index.html").read_text()
