"""
Plugin hooks, configuration options and HTML output.
"""

import logging
import ntpath
import os
import shutil

import git as gitpython
import pytest
from mkdocs.config.defaults import MkDocsConfig
from mkdocs.plugins import BasePlugin
from mkdocs.structure.files import File, Files

from mkdocs_git_authors_plugin import exclude as exclude_module
from mkdocs_git_authors_plugin import plugin as plugin_module
from mkdocs_git_authors_plugin import util
from mkdocs_git_authors_plugin.git.command import GitCommandError
from mkdocs_git_authors_plugin.git.repo import Repo
from mkdocs_git_authors_plugin.plugin import GitAuthorsPlugin
from test_basic import build_docs_setup

TAGS = "{{ git_page_authors }} {{ git_site_authors }}"


def make_plugin(**config):
    plugin = GitAuthorsPlugin()
    errors, warnings = plugin.load_config(config)
    assert errors == [] and warnings == []
    return plugin


def mkdocs_config(project, **config):
    cfg = MkDocsConfig(config_file_path=str(project / "mkdocs.yml"))
    cfg.load_dict({"site_name": "test", **config})
    errors, _ = cfg.validate()
    assert errors == []
    return cfg


@pytest.fixture
def committed_repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    r = gitpython.Repo.init(tmp_path)
    actor = gitpython.Actor("Tim", "tim@abc.com")
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "page.md").write_text("Hello\n")
    r.index.add(["docs/page.md"])
    r.index.commit("commit", author=actor, committer=actor)
    return tmp_path


@pytest.mark.parametrize(
    "command, config, enabled",
    [
        ("build", {}, True),
        ("serve", {}, True),
        ("build", {"enabled": False}, False),
        ("serve", {"enabled": False}, False),
        ("build", {"enabled_on_serve": False}, True),
        ("serve", {"enabled_on_serve": False}, False),
    ],
)
def test_enabled_and_enabled_on_serve(committed_repo, command, config, enabled):
    plugin = make_plugin(**config)
    plugin.on_startup(command=command, dirty=False)
    plugin.on_config(mkdocs_config(committed_repo))
    assert (plugin.repo() is not None) == enabled

    if not enabled:
        # Disabled hooks leave everything untouched, without needing a page
        assert plugin.on_page_content(TAGS, page=None, config={}, files=None) == TAGS
        assert plugin.on_page_context({}, page=None, config={}, nav=None) == {}


def test_on_files_skips_files_without_git_history(committed_repo):
    docs = str(committed_repo / "docs")
    plugin = make_plugin()
    config = mkdocs_config(committed_repo)
    plugin.on_config(config)

    in_memory = File("in_memory.md", src_dir=None, dest_dir="site", use_directory_urls=True)
    generated = File("generated.md", src_dir=docs, dest_dir="site", use_directory_urls=True)
    generated.generated_by = "some-plugin"
    files = Files(
        [
            File("page.md", src_dir=docs, dest_dir="site", use_directory_urls=True),
            File("image.png", src_dir=docs, dest_dir="site", use_directory_urls=True),
            in_memory,
            generated,
        ]
    )
    plugin.on_files(files, config=config)

    assert list(plugin.repo()._pages) == [committed_repo / "docs" / "page.md"]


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
    committed_repo, caplog, monkeypatch, theme, show_contribution, override, hint
):
    monkeypatch.setattr(logging.getLogger("mkdocs"), "propagate", True)
    theme_config = {"name": theme}
    if override:
        partials = committed_repo / "overrides" / "partials"
        partials.mkdir(parents=True)
        (partials / "source-file.html").write_text("")
        theme_config["custom_dir"] = "overrides"
    config = mkdocs_config(committed_repo, theme=theme_config)
    plugin = make_plugin(show_contribution=show_contribution)

    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        plugin.on_config(config)

    assert any("show_contribution" in r.message for r in caplog.records) == hint


def test_missing_docs_dir_uses_working_directory_repo(committed_repo):
    """A docs_dir that does not exist (yet) falls back to the working directory's repo."""
    config = mkdocs_config(committed_repo)
    config["docs_dir"] = str(committed_repo / "missing")
    plugin = make_plugin()
    plugin.on_config(config)
    assert os.path.realpath(plugin.repo()._root) == os.path.realpath(committed_repo)


def test_monorepo_docs_dir_outside_repo(
    committed_repo, tmp_path_factory, caplog, monkeypatch
):
    """mkdocs-monorepo-plugin moves docs_dir out of the repository: say so in the warning."""
    monkeypatch.setattr(logging.getLogger("mkdocs"), "propagate", True)
    config = mkdocs_config(committed_repo)
    plugin = make_plugin()
    plugin.on_config(config)
    config["docs_dir"] = str(tmp_path_factory.mktemp("monorepo_docs"))
    config.plugins["monorepo"] = BasePlugin()

    with caplog.at_level(logging.INFO, logger="mkdocs.plugins"):
        plugin.on_files(Files([]), config=config)

    messages = [r.message for r in caplog.records if "git-authors-plugin" in r.message]
    assert len(messages) == 1
    assert "mkdocs-monorepo-plugin" in messages[0]


def test_is_inside_different_windows_drives(monkeypatch):
    monkeypatch.setattr(os, "path", ntpath)
    assert plugin_module._is_inside("C:\\docs", "C:\\")
    assert not plugin_module._is_inside("D:\\docs", "C:\\repo")


def test_no_git_repository(tmp_path, monkeypatch):
    """Without a git repository the build fails, unless fallback_to_empty is set."""
    project = tmp_path / "project"
    shutil.copytree("tests/basic_setup/docs", str(project / "docs"))
    for name in ["mkdocs.yml", "mkdocs_fallback.yml"]:
        shutil.copyfile(f"tests/basic_setup/{name}", str(project / name))
    monkeypatch.chdir(tmp_path)

    result = build_docs_setup(str(project / "mkdocs.yml"), tmp_path / "site")
    assert result.exit_code != 0
    assert isinstance(result.exception, GitCommandError)

    result = build_docs_setup(str(project / "mkdocs_fallback.yml"), tmp_path / "site")
    assert result.exit_code == 0, result.stdout
    contents = (tmp_path / "site" / "index.html").read_text()
    # The tags are replaced with empty author lists
    assert "git_page_authors" not in contents and "git_site_authors" not in contents
    assert "<span class='git-page-authors" not in contents
    assert "<span class='git-authors'>" not in contents


def site_summary(tmp_path, monkeypatch, **config):
    monkeypatch.chdir(tmp_path)
    r = gitpython.Repo.init(tmp_path)
    for name, lines in [("Tim", 3), ("John", 1)]:
        with open(tmp_path / "page.md", "a") as f:
            f.write("line\n" * lines)
        r.index.add(["page.md"])
        actor = gitpython.Actor(name, f"{name.lower()}@abc.com")
        r.index.commit("commit", author=actor, committer=actor)

    plugin = make_plugin(**config)
    repo = Repo()
    repo.set_config(plugin.config)
    repo.page(str(tmp_path / "page.md"))
    return " ".join(util.site_authors_summary(repo.get_authors(), plugin.config).split())


def test_site_authors_summary(tmp_path, monkeypatch):
    assert site_summary(tmp_path, monkeypatch) == (
        "<span class='git-authors'> <ul> "
        '<li><a href="mailto:john@abc.com">John</a></li> '
        '<li><a href="mailto:tim@abc.com">Tim</a></li> '
        "</ul> </span>"
    )


def test_site_authors_summary_with_counts(tmp_path, monkeypatch):
    summary = site_summary(
        tmp_path,
        monkeypatch,
        show_contribution=True,
        show_line_count=True,
        show_email_address=False,
    )
    assert summary == (
        "<span class='git-authors'> <ul> "
        "<li>Tim: 3 lines (75.0%)</li> "
        "<li>John: 1 lines (25.0%)</li> "
        "</ul> </span>"
    )


def test_exclude_windows_paths(monkeypatch):
    monkeypatch.setattr(os, "sep", "/")
    assert exclude_module.exclude("folder/page.md", ["folder/*"])
    # Backslashes are valid in file names on Unix
    assert not exclude_module.exclude("folder\\page.md", ["folder/*"])

    monkeypatch.setattr(os, "sep", "\\")
    assert exclude_module.exclude("folder\\page.md", ["folder/*"])
    assert not exclude_module.exclude("other\\page.md", ["folder/*"])
