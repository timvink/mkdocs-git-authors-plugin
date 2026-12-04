"""Parsing git output, without running git."""

from datetime import datetime, timedelta, timezone

import pytest

from mkdocs_git_authors_plugin.git.porcelain import (
    UNCOMMITTED_SHA,
    BlameLine,
    is_uncommitted,
    parse_blame,
    parse_co_authors,
    synthetic_blame,
)

SHA_A = "30ed8daf1c48e4a7302de23b6ed262ab13122d31"
SHA_B = "82a3e5021b7131e31fc5b110194a77ebee907955"


def porcelain(*entries: tuple[str, str, str | None]) -> str:
    """Blame output for (sha, content, author) entries; author None repeats an earlier commit."""
    out = []
    for i, (sha, content, author) in enumerate(entries, start=1):
        out.append(f"{sha} {i} {i}" + (" 1" if author else ""))
        if author:
            name, email = author.split(" <")
            out += [
                f"author {name}",
                f"author-mail <{email}",
                "author-time 1580742131",
                "author-tz +0100",
                f"committer {name}",
                f"committer-mail <{email}",
                "committer-time 1580742131",
                "committer-tz +0100",
                "summary A commit",
                "filename docs/page.md",
            ]
        out.append(f"\t{content}")
    return "\n".join(out) + "\n"


WHEN = datetime(2020, 2, 3, 16, 2, 11, tzinfo=timezone(timedelta(hours=1)))


def test_parse_blame():
    text = porcelain(
        (SHA_A, "first", "John Doe <j.doe@example.com>"),
        (SHA_B, "", "Jane <Jane@example.com>"),
        (SHA_A, "\tindented", None),
    )
    assert parse_blame(text) == [
        BlameLine(SHA_A, "John Doe", "j.doe@example.com", WHEN, "first"),
        BlameLine(SHA_B, "Jane", "Jane@example.com", WHEN, ""),
        BlameLine(SHA_A, "John Doe", "j.doe@example.com", WHEN, "\tindented"),
    ]


@pytest.mark.parametrize(
    "content", ["'", "\r", "a\x0cb", "a b", "author x", SHA_B + " 1 1"]
)
def test_parse_blame_keeps_content(content):
    """Only "\\n" separates lines; content never looks like a header."""
    text = porcelain((SHA_A, content, "Tim <tim@abc.com>"), (SHA_A, "last", None))
    assert [line.content for line in parse_blame(text)] == [content, "last"]


def test_parse_blame_sha256_and_boundary():
    sha = "a" * 64
    text = porcelain((sha, "line", "Tim <tim@abc.com>")).replace(
        "filename", "boundary\nfilename"
    )
    assert [line.sha for line in parse_blame(text)] == [sha]


def test_parse_blame_empty():
    assert parse_blame("") == []


@pytest.mark.parametrize(
    "tz, offset",
    [
        ("+0000", timedelta(0)),
        ("+0530", timedelta(hours=5, minutes=30)),
        ("-0330", -timedelta(hours=3, minutes=30)),
        ("-1000", -timedelta(hours=10)),
        ("+1245", timedelta(hours=12, minutes=45)),
    ],
)
def test_parse_blame_timezones(tz, offset):
    text = porcelain((SHA_A, "line", "Tim <tim@abc.com>")).replace(
        "author-tz +0100", f"author-tz {tz}"
    )
    when = parse_blame(text)[0].when
    assert when.utcoffset() == offset
    assert when.timestamp() == 1580742131


@pytest.mark.parametrize(
    "text, contents",
    [
        ("", []),
        ("one", ["one"]),
        ("one\n", ["one"]),
        ("one\r\n\ntwo\n\n", ["one\r", "", "two", ""]),
    ],
)
def test_synthetic_blame(text, contents):
    assert synthetic_blame(text, WHEN) == [
        BlameLine(UNCOMMITTED_SHA, "Not Committed Yet", "not.committed.yet", WHEN, c)
        for c in contents
    ]


@pytest.mark.parametrize(
    "message, co_authors",
    [
        ("title", []),
        (
            "title\n\nCo-authored-by: Jane Doe <jane@abc.com>",
            [("Jane Doe", "jane@abc.com")],
        ),
        ("title\n\nco-authored-by:Jane<jane@abc.com>  ", [("Jane", "jane@abc.com")]),
        ("title\n\n  CO-AUTHORED-BY: Jane <jane@abc.com>", [("Jane", "jane@abc.com")]),
        (
            "title\n\nCo-authored-by: A <a@abc.com>\nCo-authored-by: B <b@abc.com>\n",
            [("A", "a@abc.com"), ("B", "b@abc.com")],
        ),
        ("Not-Co-authored-by: Jane <jane@abc.com>", []),
        ("Co-authored-by: Jane <jane@abc.com> and <john@abc.com>", []),
        ("Co-authored-by:  <empty-name@abc.com>", []),
        ("Co-authored-by: Jane <>", []),
        ("See the Co-authored-by: Jane <jane@abc.com> trailer", []),
    ],
)
def test_parse_co_authors(message, co_authors):
    assert parse_co_authors(message) == co_authors


@pytest.mark.parametrize(
    "sha, uncommitted",
    [("0" * 40, True), ("0" * 64, True), ("0" * 39 + "1", False)],
)
def test_is_uncommitted(sha, uncommitted):
    assert is_uncommitted(sha) == uncommitted
