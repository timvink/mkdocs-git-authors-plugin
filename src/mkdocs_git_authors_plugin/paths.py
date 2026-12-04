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
    for base in (docs_dir, root):
        candidate = (base / edit_uri).resolve()
        if candidate.is_file() and is_inside(candidate.parent, root):
            return candidate
    return None


def directories_up_to(directory: str | Path, root: str | Path) -> list[Path] | None:
    """
    directory and its parents up to and including root, resolving symlinks;
    None if root is not among them. Directories are compared by identity, so
    different spellings of a path on a case-insensitive file system match.
    """
    directories = []
    for parent in (path := Path(os.path.realpath(directory)), *path.parents):
        directories.append(parent)
        try:
            if os.path.samefile(parent, root):
                return directories
        except OSError:  # a directory that does not exist
            continue
    return None


def is_inside(path: str | Path, root: str | Path) -> bool:
    """Whether path is root or lies inside it, resolving symlinks."""
    return directories_up_to(path, root) is not None


def nested_repository(path: Path, root: Path) -> Path | None:
    """
    The innermost directory below root that holds path and has a `.git` entry,
    like a git submodule; None if there is none.
    """
    directories = directories_up_to(path.parent, root) or [root]
    return next((d for d in directories[:-1] if (d / ".git").exists()), None)


def is_excluded(src_path: str, globs: Iterable[str]) -> bool:
    """Whether src_path matches one of the globs, like `folder/*` or `*.md`."""
    # Match Windows paths (a\b) against the same globs (a/b), but keep
    # backslashes on Unix, where they are valid in file names.
    candidates = {src_path, src_path.replace(os.sep, "/")}
    return any(fnmatch.fnmatchcase(path, glob) for glob in globs for path in candidates)
