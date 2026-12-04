"""Run git commands."""

import hashlib
import os
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import NamedTuple


class GitError(Exception):
    """A git command failed, or git is not installed."""


def run_git(*args: str, cwd: Path) -> str:
    """Run `git *args` in cwd and return its output, decoding invalid UTF-8 leniently."""
    command = ["git", *args]
    try:
        result = subprocess.run(command, cwd=cwd, capture_output=True, check=False)
    except FileNotFoundError as e:
        raise GitError("git is not installed or not on PATH") from e
    if result.returncode:
        stderr = result.stderr.decode("utf-8", errors="replace").strip()
        raise GitError(
            f"Command '{' '.join(command)}' failed with return code {result.returncode}: {stderr}"
        )
    return result.stdout.decode("utf-8", errors="replace")


def repo_root(path: Path) -> Path:
    """The root of the git repository containing path."""
    return Path(run_git("rev-parse", "--show-toplevel", cwd=path).rstrip("\n"))


def is_shallow(root: Path) -> bool:
    return (
        run_git("rev-parse", "--is-shallow-repository", cwd=root).rstrip("\n") == "true"
    )


def commit_count(root: Path) -> int:
    return int(run_git("rev-list", "--count", "HEAD", cwd=root))


def blame(
    file: Path, *, cwd: Path, ignore_revs: Path | None = None, copy_detection: int = 0
) -> str:
    """`git blame --porcelain` output for file, ignoring whitespace changes."""
    args = ["blame", "--porcelain", "--encoding=UTF-8", "-w", *["-C"] * copy_detection]
    if ignore_revs is not None:
        args += ["--ignore-revs-file", str(ignore_revs)]
    return run_git(*args, "--", _relative(file, cwd), cwd=cwd)


def _relative(file: Path, cwd: Path) -> str:
    """
    file relative to cwd, resolving symlinked directories but not the file itself,
    as git only accepts paths inside the repository it runs in.
    """
    try:
        return os.path.relpath(
            Path(os.path.realpath(file.parent)) / file.name, os.path.realpath(cwd)
        )
    except ValueError:  # on another Windows drive, so git fails with a GitError
        return str(file)


# SHAs per `git log` call: 200 sha256 ids stay well below Windows' 32767-character command line
COMMITS_PER_CALL = 200


def commit_messages(shas: Iterable[str], *, cwd: Path) -> dict[str, str]:
    """
    The message of each commit, by SHA, from one `git log` call per
    COMMITS_PER_CALL SHAs. Unknown SHAs are left out.
    """
    shas = sorted(set(shas))
    messages = {}
    for i in range(0, len(shas), COMMITS_PER_CALL):
        # An explicit format, so user config like format.pretty cannot hide the message body
        output = run_git(
            "log",
            "--no-walk=unsorted",
            "--ignore-missing",
            "--no-show-signature",
            "--encoding=UTF-8",
            "--format=%H%x00%B%x00",
            *shas[i : i + COMMITS_PER_CALL],
            "--",
            cwd=cwd,
        )
        # Records are "SHA\0message\0", separated by newlines
        fields = output.split("\0")
        for sha, message in zip(fields[::2], fields[1::2]):
            messages[sha.strip()] = message
    return messages


def replace_refs(root: Path) -> str:
    """The replaced commits, which change history and commit messages."""
    return run_git(
        "for-each-ref", "--format=%(refname) %(objectname)", "refs/replace/", cwd=root
    )


class RepoState(NamedTuple):
    """What `git blame` output depends on, besides the blamed file and the command line."""

    head: str | None
    """None in a repository without commits."""
    index: str
    """A digest of the staged files, as blame follows staged renames."""
    config: str
    """The effective git config, which may set mailmaps, attributes, filters and replace refs."""
    replace_refs: str
    mailmap_blob: str | None
    """The object `mailmap.blob` names, if set."""
    files: tuple[Path, ...]
    """
    Files git may read: a merge in progress, shallow boundaries, grafts,
    mailmaps and ignore-revs files named in the config.
    """
    attributes: tuple[Path, ...]
    """Attributes files outside the work tree."""


def repo_state(root: Path) -> RepoState:
    head = _rev_parse("HEAD", root)
    git_dir, common_dir = (
        root / path
        for path in run_git(
            "rev-parse", "--absolute-git-dir", "--git-common-dir", cwd=root
        ).splitlines()
    )
    config = run_git("config", "--list", "-z", cwd=root)
    values: dict[str, list[str]] = {}
    for entry in config.split("\0"):
        key, _, value = entry.partition("\n")
        values.setdefault(key, []).append(value)
    xdg_config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    attributes_file = (
        root / Path(values["core.attributesfile"][-1]).expanduser()
        if "core.attributesfile" in values
        else Path(xdg_config) / "git" / "attributes"
    )
    mailmap_blob = values.get("mailmap.blob", [None])[-1]
    return RepoState(
        head=head,
        index=_digest(run_git("ls-files", "--stage", "-z", cwd=root)),
        config=config,
        replace_refs=replace_refs(root),
        mailmap_blob=mailmap_blob and _rev_parse(mailmap_blob, root),
        files=(
            git_dir / "MERGE_HEAD",
            common_dir / "shallow",
            common_dir / "info" / "grafts",
            *(
                root / Path(value).expanduser()
                for key in ("mailmap.file", "blame.ignorerevsfile")
                for value in values.get(key, [])
            ),
        ),
        attributes=(common_dir / "info" / "attributes", attributes_file),
    )


def _rev_parse(name: str, root: Path) -> str | None:
    try:
        return run_git("rev-parse", "--verify", "-q", name, cwd=root).rstrip("\n")
    except GitError:
        return None


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def is_untracked_new(file: Path, *, cwd: Path) -> bool:
    """
    Whether file is not committed yet but git would track it: untracked and not
    ignored, or staged in a repository without commits.
    """
    if not file.is_file():
        return False
    # Literal, so names like ":page.md" or "[a].md" are not pathspec magic or globs
    args = ["--literal-pathspecs", "ls-files", "--others", "--exclude-standard"]
    try:
        run_git("rev-parse", "--verify", "-q", "HEAD", cwd=cwd)
    except GitError:
        # Without commits, staged files are not in HEAD either
        args.append("--cached")
    try:
        return bool(run_git(*args, "--", _relative(file, cwd), cwd=cwd))
    except GitError:
        return False
