"""Rendering authors as HTML and template data."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from mkdocs_git_authors_plugin import render
from mkdocs_git_authors_plugin.aggregate import site_stats
from mkdocs_git_authors_plugin.model import Author, PageStats

WHEN = datetime(2024, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=-3, minutes=-30)))
TIM = Author("Tim", "tim@abc.com")
JANE = Author("Jane", "jane@abc.com")


@pytest.fixture
def stats():
    page = PageStats(
        Path("a.md"),
        total_lines=3,
        lines={"tim@abc.com": 2, "jane@abc.com": 1},
        last={"tim@abc.com": WHEN, "jane@abc.com": WHEN},
        names={"tim@abc.com": "Tim", "jane@abc.com": "Jane"},
    )
    other = PageStats(
        Path("b.md"),
        total_lines=1,
        lines={"tim@abc.com": 1},
        names={"tim@abc.com": "Tim"},
    )
    return page, site_stats([page, other])


@pytest.mark.parametrize(
    "options, authors, expected",
    [
        ({}, [], ""),
        (
            {},
            [TIM, JANE],
            '<a href="mailto:tim@abc.com">Tim</a>, <a href="mailto:jane@abc.com">Jane</a>',
        ),
        ({"show_email_address": False}, [TIM, JANE], "Tim, Jane"),
        (
            {"href": "https://x/{name}/{email}"},
            [TIM],
            '<a href="https://x/Tim/tim@abc.com">Tim</a>',
        ),
        # The contribution is only shown with more than one author
        ({"show_contribution": True, "show_email_address": False}, [TIM], "Tim"),
        (
            {"show_contribution": True, "show_email_address": False},
            [TIM, JANE],
            "Tim (66.67%), Jane (33.33%)",
        ),
    ],
)
def test_page_authors_html(stats, make_plugin, options, authors, expected):
    page, _ = stats
    html = render.page_authors_html(authors, page, make_plugin(**options).config)
    assert html == f"<span class='git-page-authors git-authors'>{expected}</span>"


@pytest.mark.parametrize(
    "options, items",
    [
        (
            {},
            [
                '<a href="mailto:tim@abc.com">Tim</a>',
                '<a href="mailto:jane@abc.com">Jane</a>',
            ],
        ),
        (
            {"show_email_address": False, "show_line_count": True},
            ["Tim: 3 lines", "Jane: 1 lines"],
        ),
        (
            {"show_email_address": False, "show_contribution": True},
            ["Tim (75.0%)", "Jane (25.0%)"],
        ),
    ],
)
def test_site_authors_html(stats, make_plugin, options, items):
    _, site = stats
    html = render.site_authors_html([TIM, JANE], site, make_plugin(**options).config)
    assert html == (
        "\n<span class='git-authors'>\n    <ul>\n        "
        + "".join(f"\n    <li>{item}</li>\n    " for item in items)
        + "\n    </ul>\n</span>\n    "
    )


def test_html_is_escaped(make_plugin):
    author = Author('Tim "&" O\'Brien', "tim@abc.com")
    page = PageStats(Path("a.md"), 1, {"tim@abc.com": 1})
    config = make_plugin(href="https://x/?name={name}&email={email}").config
    escaped = "Tim &quot;&amp;&quot; O&#x27;Brien"
    href = f"https://x/?name={escaped}&amp;email=tim@abc.com"
    assert render.page_authors_html([author], page, config) == (
        f"<span class='git-page-authors git-authors'><a href=\"{href}\">{escaped}</a></span>"
    )
    assert f'<li><a href="{href}">{escaped}</a></li>' in render.site_authors_html(
        [author], site_stats([page]), config
    )


def test_authors_to_dicts(stats, make_plugin):
    page, site = stats
    config = make_plugin().config
    unknown = Author("Unknown", "unknown@abc.com")
    date = WHEN.strftime("%c %z")
    assert render.authors_to_dicts([TIM, unknown], page, site, config) == [
        {
            "name": "Tim",
            "email": "tim@abc.com",
            "last_datetime": date,
            "lines": 2,
            "lines_all_pages": 3,
            "contribution": "66.67%",
            "contribution_all_pages": "75.0%",
            "url": "mailto:tim@abc.com",
            "avatar": None,
        },
        {
            "name": "Unknown",
            "email": "unknown@abc.com",
            "last_datetime": None,
            "lines": 0,
            "lines_all_pages": 0,
            "contribution": "0.0%",
            "contribution_all_pages": "0.0%",
            "url": "mailto:unknown@abc.com",
            "avatar": None,
        },
    ]
    # Without a page, the values are for the whole site
    assert render.authors_to_dicts([JANE], None, site, config) == [
        {
            "name": "Jane",
            "email": "jane@abc.com",
            "last_datetime": None,
            "lines": 1,
            "lines_all_pages": 1,
            "contribution": "25.0%",
            "contribution_all_pages": "25.0%",
            "url": "mailto:jane@abc.com",
            "avatar": None,
        }
    ]


@pytest.mark.parametrize(
    "html, expected",
    [
        ("{{ git_page_authors }}", "PAGE"),
        ("{{git_site_authors}}", "SITE"),
        (
            "{{  GIT_Page_Authors\n}} and {{ git_site_authors }} {{ git_page_authors }}",
            "PAGE and SITE PAGE",
        ),
        (
            "{{ git_authors }} {{ git_page_authors",
            "{{ git_authors }} {{ git_page_authors",
        ),
    ],
)
def test_replace_tags(html, expected):
    assert render.replace_tags(html, "PAGE", "SITE") == expected


def test_replace_tags_inserts_text_literally():
    assert (
        render.replace_tags("{{ git_page_authors }}", r"Tim \1 \g<0>", "")
        == r"Tim \1 \g<0>"
    )
