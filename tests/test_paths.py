"""Mapping pages to files with git history, and excluding pages."""

import ntpath
import os
import sys

import pytest
from mkdocs.structure.files import File

from mkdocs_git_authors_plugin.paths import (
    git_path,
    is_excluded,
    is_inside,
    nested_repository,
)


@pytest.fixture
def project(tmp_path):
    for path in ("repo/docs/page.md", "repo/src/mod.py", "outside.py"):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("")
    return tmp_path / "repo"


def test_git_path_of_source_file(project):
    file = File(
        "page.md",
        src_dir=str(project / "docs"),
        dest_dir="site",
        use_directory_urls=True,
    )
    assert git_path(file, project / "docs", project, {}) == project / "docs" / "page.md"


@pytest.mark.parametrize(
    "edit_uri, edit_paths, expected",
    [
        (None, {}, None),
        ("../src/mod.py", {}, "src/mod.py"),
        ("src/mod.py#L1", {}, "src/mod.py"),
        ("src/mod.py?plain=1", {}, "src/mod.py"),
        (None, {"gen.md": "src/mod.py"}, "src/mod.py"),
        ("src/missing.py", {}, None),
        ("src", {}, None),
        ("../outside.py", {}, None),
    ],
)
def test_git_path_of_generated_file(
    project, make_generated_file, edit_uri, edit_paths, expected
):
    file = make_generated_file("gen.md", "")
    file.edit_uri = edit_uri
    result = git_path(file, project / "docs", project, edit_paths)
    assert result == (expected and (project / expected).resolve())


def test_git_path_of_in_memory_file(project, make_generated_file):
    assert (
        git_path(
            make_generated_file("gen.md", "", generated_by=None),
            project / "docs",
            project,
            {},
        )
        is None
    )


def test_nested_repository(project):
    (project / "docs" / "sub" / ".git").mkdir(parents=True)
    sub = (project / "docs" / "sub").resolve()
    assert (
        nested_repository(project / "docs" / "sub" / "deep" / "page.md", project) == sub
    )
    assert nested_repository(project / "docs" / "sub" / "page.md", project) == sub
    assert nested_repository(project / "docs" / "page.md", project) is None
    assert nested_repository(project.parent / "outside.py", project) is None


def test_is_inside(project):
    assert is_inside(project, project)
    assert is_inside(project / "docs", project)
    assert not is_inside(project.parent, project)


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privileges")
def test_is_inside_resolves_symlinks(project):
    os.symlink(project / "docs", project.parent / "docs_link")
    assert is_inside(project.parent / "docs_link", project)


def test_is_inside_different_windows_drives(monkeypatch):
    monkeypatch.setattr(os, "path", ntpath)
    assert is_inside("C:\\docs", "C:\\")
    assert not is_inside("D:\\docs", "C:\\repo")


@pytest.mark.parametrize(
    "src_path, globs, excluded",
    [
        ("page.md", [], False),
        ("page.md", ["page.md"], True),
        ("folder/page.md", ["folder/*"], True),
        ("folder/page.md", ["*.md"], True),
        ("folder/page.md", ["other/*"], False),
        ("Page.md", ["page.md"], False),
    ],
)
def test_is_excluded(src_path, globs, excluded):
    assert is_excluded(src_path, globs) == excluded


@pytest.mark.parametrize(
    "sep, src_path, excluded",
    [
        ("/", "folder/page.md", True),
        # Backslashes are valid in file names on Unix
        ("/", "folder\\page.md", False),
        ("\\", "folder\\page.md", True),
        ("\\", "other\\page.md", False),
    ],
)
def test_is_excluded_windows_paths(monkeypatch, sep, src_path, excluded):
    monkeypatch.setattr(os, "sep", sep)
    assert is_excluded(src_path, ["folder/*"]) == excluded
