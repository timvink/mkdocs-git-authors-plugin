"""Counting blamed lines per author and ranking authors, without running git."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mkdocs_git_authors_plugin.aggregate import (
    contribution,
    page_stats,
    rank_authors,
    site_stats,
)
from mkdocs_git_authors_plugin.git.porcelain import BlameLine
from mkdocs_git_authors_plugin.model import Author

DAY = [datetime(2024, 1, d, tzinfo=timezone(timedelta(hours=1))) for d in range(1, 10)]


def line(
    author: str, content: str = "x", sha: str | None = None, day: int = 0
) -> BlameLine:
    """A blamed line by "Name <email>"; the SHA defaults to one commit per author."""
    name, email = author.removesuffix(">").split(" <")
    return BlameLine(sha or email, name, email, DAY[day], content)


def stats(*lines: BlameLine, path="page.md", co_authors=None, **options):
    return page_stats(Path(path), lines, co_authors or {}, **options)


TIM = "Tim <tim@abc.com>"
JANE = "Jane <jane@abc.com>"


def test_page_stats():
    page = stats(
        line(TIM, day=2), line(JANE, day=1), line(TIM, day=0), line(JANE, day=3)
    )
    assert page.total_lines == 4
    assert page.lines == {"tim@abc.com": 2, "jane@abc.com": 2}
    assert page.last == {"tim@abc.com": DAY[2], "jane@abc.com": DAY[3]}


def test_emails_are_lowercased_and_the_first_name_wins():
    page = stats(
        line("Tim <Tim@ABC.com>", sha="a"), line("Tim Vink <tim@abc.com>", sha="b")
    )
    assert page.lines == {"tim@abc.com": 2}
    assert page.names == {"tim@abc.com": "Tim"}


@pytest.mark.parametrize(
    "count_empty_lines, total, lines",
    [
        (True, 5, {"tim@abc.com": 5}),
        (False, 1, {"tim@abc.com": 1}),
    ],
)
def test_count_empty_lines(count_empty_lines, total, lines):
    page = stats(
        *(line(TIM, c) for c in ["text", "", "   ", "\t", "\r"]),
        count_empty_lines=count_empty_lines,
    )
    assert (page.total_lines, page.lines) == (total, lines)


def test_ignore_authors():
    page = stats(line(TIM), line(JANE), line(JANE), ignore_authors=["JANE@abc.com"])
    assert (page.total_lines, page.lines) == (1, {"tim@abc.com": 1})
    assert rank_authors(page, site_stats([page])) == [Author("Tim", "tim@abc.com")]


def test_co_authors():
    co_authors = {
        "pair": [
            # The commit author listed with different case is no extra author
            ("Tim", "TIM@abc.com"),
            ("Jane", "Jane@abc.com"),
            ("Jane", "jane@abc.com"),
            ("Ignored", "ignored@abc.com"),
        ]
    }
    page = stats(
        line(TIM),
        line(TIM, sha="pair"),
        co_authors=co_authors,
        ignore_authors=["ignored@abc.com"],
    )
    # Co-authored lines count for each author, but only once in the total
    assert (page.total_lines, page.lines) == (2, {"tim@abc.com": 2, "jane@abc.com": 1})


def test_co_authors_of_an_ignored_author():
    """A line counts towards the total when anyone is credited, so no one exceeds 100%."""
    page = stats(
        line(JANE),
        line("Bot <bot@abc.com>", sha="bot"),
        line("Bot <bot@abc.com>", "", sha="bot"),
        co_authors={"bot": [("Jane", "jane@abc.com")]},
        ignore_authors=["bot@abc.com"],
        count_empty_lines=False,
    )
    assert (page.total_lines, page.lines) == (2, {"jane@abc.com": 2})
    assert contribution(page, "jane@abc.com") == 1.0


def test_co_authors_are_seen_before_the_commit_author():
    page = stats(
        line(TIM, sha="a"),
        line("Jane Doe <jane@abc.com>", sha="b"),
        line(TIM, sha="c"),
        co_authors={"a": [("Jane", "jane@abc.com")], "c": [("John", "john@abc.com")]},
    )
    assert list(page.names.items()) == [
        ("jane@abc.com", "Jane"),
        ("tim@abc.com", "Tim"),
        ("john@abc.com", "John"),
    ]
    # Credited lines keep the order in which authors were credited
    assert list(page.lines) == ["tim@abc.com", "jane@abc.com", "john@abc.com"]


def test_site_stats():
    a = stats(line(TIM, sha="1"), line("Jane <jane@abc.com>", sha="2"), path="a.md")
    b = stats(
        line("Jane Doe <jane@abc.com>", sha="3"),
        line("Bot <bot@abc.com>"),
        path="b.md",
        ignore_authors=["bot@abc.com"],
    )
    site = site_stats([a, b])
    assert site.pages == {Path("a.md"): a, Path("b.md"): b}
    assert site.authors == {
        "tim@abc.com": Author("Tim", "tim@abc.com"),
        "jane@abc.com": Author("Jane", "jane@abc.com"),
        "bot@abc.com": Author("Bot", "bot@abc.com"),
    }
    # Authors without counted lines are left out
    assert site.lines == {"tim@abc.com": 1, "jane@abc.com": 2}
    assert site.total_lines == 3


def test_contribution_of_empty_page():
    assert contribution(stats(), "tim@abc.com") == 0.0


def ranked(*lines, **options):
    """The emails of the ranked page and site authors."""
    page = stats(*lines)
    site = site_stats([page])
    return [a.email for a in rank_authors(page, site, **options)], [
        a.email for a in rank_authors(site, site, **options)
    ]


@pytest.mark.parametrize(
    "by_contribution, expected",
    [
        # Case-sensitive, and ties keep the order in which authors were first credited
        (False, ["zed@abc.com", "anna@abc.com", "anna2@abc.com", "bob@abc.com"]),
        (True, ["bob@abc.com", "anna@abc.com", "zed@abc.com", "anna2@abc.com"]),
    ],
)
def test_rank_authors(by_contribution, expected):
    page, site = ranked(
        line("anna <anna@abc.com>"),
        line("bob <bob@abc.com>"),
        line("bob <bob@abc.com>"),
        line("Zed <zed@abc.com>"),
        line("anna <anna2@abc.com>"),
        by_contribution=by_contribution,
    )
    assert page == site == expected


@pytest.mark.parametrize(
    "threshold, expected",
    [
        (0, ["big", "mid", "tiny"]),
        (1, ["big", "mid"]),
        (25, ["big"]),
        # Inclusive
        (75, ["big"]),
        (76, []),
    ],
)
def test_authorship_threshold(threshold, expected):
    lines = (
        [line("Big <big@abc.com>")] * 150
        + [line("Mid <mid@abc.com>")] * 49
        + [line("Tiny <tiny@abc.com>")]
    )
    page, site = ranked(*lines, by_contribution=True, threshold=threshold)
    assert page == site == [f"{name}@abc.com" for name in expected]


def test_authorship_threshold_keeps_a_sole_author():
    """A sole author has all credited lines, so any threshold keeps them."""
    lines = [line(TIM), line("Bot <bot@abc.com>")]
    page = stats(*lines, ignore_authors=["bot@abc.com"])
    site = site_stats([page])
    assert rank_authors(page, site, threshold=100) == [Author("Tim", "tim@abc.com")]
    assert rank_authors(site, site, threshold=100) == [Author("Tim", "tim@abc.com")]
