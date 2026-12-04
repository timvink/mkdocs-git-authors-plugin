"""Keys that tell when `git blame` output can be reused across `mkdocs serve` rebuilds."""

import hashlib
import os
import re
import stat
from collections.abc import Iterable
from pathlib import Path

from mkdocs_git_authors_plugin.paths import directories_up_to

_FILTER = re.compile(r"(?:^|\s)filter=", re.MULTILINE)


def file_key(path: Path) -> tuple | None:
    """
    A file's type, modification time and size, with a symlink's target or a
    regular file's content digest; None if it does not exist.
    """
    try:
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode):
            content = os.readlink(path)
        elif stat.S_ISREG(st.st_mode):
            content = hashlib.sha256(path.read_bytes()).hexdigest()
        else:
            content = None
    except OSError:
        return None
    return stat.S_IFMT(st.st_mode), st.st_mtime_ns, st.st_size, content


def attributes_files(path: Path, root: Path) -> list[Path]:
    """The .gitattributes files that may apply to path, from root down to its directory."""
    directories = directories_up_to(path.parent, root) or [Path(os.path.realpath(root))]
    return [directory / ".gitattributes" for directory in reversed(directories)]


def assigns_filter(paths: Iterable[Path]) -> bool:
    """Whether an attributes file assigns a filter driver, which may change file content."""
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if _FILTER.search(text):
            return True
    return False
