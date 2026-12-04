"""Parse `git blame --porcelain` output and commit messages, without running git."""

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

UNCOMMITTED_SHA = "0" * 40
_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_CO_AUTHOR = re.compile(
    r"co-authored-by:\s*([^<>\s][^<>]*?)\s*<([^<>]+)>", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class BlameLine:
    sha: str
    author: str
    email: str
    when: datetime
    content: str


def parse_blame(text: str) -> list[BlameLine]:
    """
    Parse `git blame --porcelain` output into one BlameLine per line of the file.

    Each line has a header starting with the commit SHA. The commit's metadata
    (author, author-mail, ...) follows only the first time a commit appears,
    and the line's content follows prefixed with a TAB.
    """
    commits: dict[str, dict[str, str]] = {}
    lines = []
    sha = ""
    # Content lines may contain other line separators, so split on "\n" only
    for line in text.split("\n"):
        if line.startswith("\t"):
            meta = commits[sha]
            lines.append(
                BlameLine(
                    sha=sha,
                    author=meta["author"],
                    email=meta["author-mail"].strip("<>"),
                    when=_timestamp(meta["author-time"], meta["author-tz"]),
                    content=line[1:],
                )
            )
            continue
        key, _, value = line.partition(" ")
        if _SHA.fullmatch(key):
            sha = key
            commits.setdefault(sha, {})
        elif line:
            commits[sha][key] = value
    return lines


def synthetic_blame(text: str, when: datetime) -> list[BlameLine]:
    """Attribute every line of a new file to 'Not Committed Yet', as git blame does for uncommitted lines."""
    contents = text.split("\n")
    if contents[-1] == "":
        contents.pop()
    return [
        BlameLine(
            UNCOMMITTED_SHA, "Not Committed Yet", "not.committed.yet", when, content
        )
        for content in contents
    ]


def is_uncommitted(sha: str) -> bool:
    """Whether sha marks uncommitted lines: 40 zeros, or 64 in a SHA-256 repository."""
    return not sha.strip("0")


def parse_co_authors(message: str) -> list[tuple[str, str]]:
    """The (name, email) of each `Co-authored-by: Name <email>` trailer in a commit message."""
    return [
        (m[1], m[2])
        for line in message.split("\n")
        if (m := _CO_AUTHOR.fullmatch(line.strip()))
    ]


def _timestamp(seconds: str, tz: str) -> datetime:
    """An aware datetime from a Unix timestamp and a +hhmm offset."""
    sign = -1 if tz[0] == "-" else 1
    offset = timedelta(hours=int(tz[1:3]), minutes=int(tz[3:5]))
    return datetime.fromtimestamp(int(seconds), timezone(sign * offset))
