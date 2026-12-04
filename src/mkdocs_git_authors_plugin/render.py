"""Render authors as HTML and as template data."""

import re
from datetime import datetime
from html import escape
from typing import Any

from mkdocs_git_authors_plugin.aggregate import contribution
from mkdocs_git_authors_plugin.config import GitAuthorsPluginConfig
from mkdocs_git_authors_plugin.model import Author, PageStats, SiteStats

_PAGE_TAG = re.compile(r"\{\{\s*git_page_authors\s*\}\}", re.IGNORECASE)
_SITE_TAG = re.compile(r"\{\{\s*git_site_authors\s*\}\}", re.IGNORECASE)


def percent(fraction: float) -> str:
    return f"{round(fraction * 100, 2)}%"


def format_datetime(dt: datetime) -> str:
    return dt.strftime("%c %z")


def page_authors_html(
    authors: list[Author], page: PageStats, config: GitAuthorsPluginConfig
) -> str:
    """The page's authors, with their contribution when there is more than one."""
    show_contribution = config.show_contribution and len(authors) > 1
    summary = ", ".join(
        _author_html(a, config)
        + (f" ({percent(contribution(page, a.email))})" if show_contribution else "")
        for a in authors
    )
    return f"<span class='git-page-authors git-authors'>{summary}</span>"


def site_authors_html(
    authors: list[Author], site: SiteStats, config: GitAuthorsPluginConfig
) -> str:
    """A list of the site's authors, with their line count and contribution if configured."""
    items = "".join(
        "\n    <li>"
        + _author_html(a, config)
        + (f": {site.lines[a.email]} lines" if config.show_line_count else "")
        + (
            f" ({percent(contribution(site, a.email))})"
            if config.show_contribution
            else ""
        )
        + "</li>\n    "
        for a in authors
    )
    return f"\n<span class='git-authors'>\n    <ul>\n        {items}\n    </ul>\n</span>\n    "


def author_url(author: Author, config: GitAuthorsPluginConfig) -> str | None:
    """The authors_file url, else the href when show_email_address is set."""
    if author.url:
        return author.url
    if config.show_email_address:
        return config.href.format(email=author.email, name=author.name)
    return None


def _author_html(author: Author, config: GitAuthorsPluginConfig) -> str:
    url = author_url(author, config)
    name = escape(author.name)
    return name if url is None else f'<a href="{escape(url)}">{name}</a>'


def authors_to_dicts(
    authors: list[Author],
    page: PageStats | None,
    site: SiteStats,
    config: GitAuthorsPluginConfig,
) -> list[dict[str, Any]]:
    """
    Template data for authors. Lines, contribution and date are for the page,
    or for the whole site (without a date) when there is no page.
    """
    scope = site if page is None else page
    last = {} if page is None else page.last
    return [
        {
            "name": a.name,
            "email": a.email,
            "last_datetime": format_datetime(last[a.email])
            if a.email in last
            else None,
            "lines": scope.lines.get(a.email, 0),
            "lines_all_pages": site.lines.get(a.email, 0),
            "contribution": percent(contribution(scope, a.email)),
            "contribution_all_pages": percent(contribution(site, a.email)),
            "url": author_url(a, config),
            "avatar": a.avatar,
        }
        for a in authors
    ]


def replace_tags(html: str, page_authors: str, site_authors: str) -> str:
    """Replace the {{ git_page_authors }} and {{ git_site_authors }} tags in page HTML."""
    html = _SITE_TAG.sub(lambda _: site_authors, html)
    return _PAGE_TAG.sub(lambda _: page_authors, html)
