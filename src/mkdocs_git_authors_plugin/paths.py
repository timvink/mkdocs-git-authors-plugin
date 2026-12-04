"""Which file's git history describes a page, and which pages to skip."""

import fnmatch
import os
from collections.abc import Iterable, Mapping
from pathlib import Path

from mkdocs.structure.files import File


def git_path(
    file: File, docs_dir: Path, root: Path, edit_paths: Mapping[str, str]
) -> Path | None:
    """
    The file whose git history describes `file`, or None if it has none.

    Generated files have no history of their own. When the generating plugin
    points the edit link at a source file (`File.edit_uri`, or mkdocs-gen-files'
    `set_edit_path`), use that file, relative to docs_dir or else to root.
    """
    if not getattr(file, "generated_by", None):
        return Path(file.abs_src_path) if file.abs_src_path else None
    edit_uri = getattr(file, "edit_uri", None) or edit_paths.get(file.src_uri)
    if not edit_uri:
        return None
    edit_uri = edit_uri.split("#")[0].split("?")[0]
    root = root.resolve()
    for base in (docs_dir, root):
        candidate = (base / edit_uri).resolve()
        if candidate.is_file() and root in candidate.parents:
            return candidate
    return None


def is_inside(path: str | Path, root: str | Path) -> bool:
    """Whether path is root or lies inside it, resolving symlinks."""
    path, root = (os.path.normcase(os.path.realpath(p)) for p in (path, root))
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:  # different drives on Windows
        return False


def nested_repository(path: Path, root: Path) -> Path | None:
    """
    The innermost directory below root that holds path and has a `.git` entry,
    like a git submodule; None if there is none.
    """
    directory, root = (Path(os.path.realpath(p)) for p in (path.parent, root))
    while root in directory.parents:
        if (directory / ".git").exists():
            return directory
        directory = directory.parent
    return None


def is_excluded(src_path: str, globs: Iterable[str]) -> bool:
    """Whether src_path matches one of the globs, like `folder/*` or `*.md`."""
    # Match Windows paths (a\b) against the same globs (a/b), but keep
    # backslashes on Unix, where they are valid in file names.
    candidates = {src_path, src_path.replace(os.sep, "/")}
    return any(fnmatch.fnmatchcase(path, glob) for glob in globs for path in candidates)
