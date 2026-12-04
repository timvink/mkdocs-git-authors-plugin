"""Run git commands."""

import subprocess
from pathlib import Path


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
    return run_git(*args, "--", str(file), cwd=cwd)


def commit_message(sha: str, *, cwd: Path) -> str:
    # An explicit format, so user config like format.pretty cannot hide the message body
    return run_git("log", "-1", "--encoding=UTF-8", "--format=%B", sha, cwd=cwd)


def is_untracked_new(file: Path, *, cwd: Path) -> bool:
    """
    Whether file is not committed yet but git would track it: untracked and not
    ignored, or staged in a repository without commits.
    """
    if not file.is_file():
        return False
    args = ["ls-files", "--others", "--exclude-standard"]
    try:
        run_git("rev-parse", "--verify", "-q", "HEAD", cwd=cwd)
    except GitError:
        # Without commits, staged files are not in HEAD either
        args.append("--cached")
    try:
        return bool(run_git(*args, "--", str(file), cwd=cwd))
    except GitError:
        return False
