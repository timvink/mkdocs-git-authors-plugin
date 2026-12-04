"""Count blamed lines per author, and rank authors."""

from collections.abc import Collection, Iterable, Mapping, Sequence
from pathlib import Path

from mkdocs_git_authors_plugin.git.porcelain import BlameLine
from mkdocs_git_authors_plugin.model import Author, PageStats, SiteStats


def page_stats(
    path: Path,
    blame: Iterable[BlameLine],
    co_authors: Mapping[str, Sequence[tuple[str, str]]],
    *,
    ignore_authors: Collection[str] = (),
    count_empty_lines: bool = True,
) -> PageStats:
    """
    Credit each line to its commit's author and co-authors (by commit SHA).

    Emails are compared lowercased. A line counts towards the page's total
    when anyone is credited for it.
    """
    ignored = {email.lower() for email in ignore_authors}
    stats = PageStats(path)
    commits = set()
    for line in blame:
        email = line.email.lower()
        line_co_authors = [
            (name, e.lower()) for name, e in co_authors.get(line.sha, ())
        ]
        if line.sha not in commits:
            commits.add(line.sha)
            for name, co_email in line_co_authors:
                stats.names.setdefault(co_email, name)
            stats.names.setdefault(email, line.author)
        # Whitespace-only lines (including a CRLF line's "\r") are empty
        if not (count_empty_lines or line.content.strip()):
            continue
        credited = [] if email in ignored else [email]
        for _, co_email in line_co_authors:
            if (
                co_email not in ignored
                and co_email != email
                and co_email not in credited
            ):
                credited.append(co_email)
        if credited:
            stats.total_lines += 1
        for e in credited:
            stats.lines[e] = stats.lines.get(e, 0) + 1
            if e not in stats.last or line.when > stats.last[e]:
                stats.last[e] = line.when
    return stats


def site_stats(
    pages: Iterable[PageStats], profiles: Mapping[str, Mapping[str, str]] = {}
) -> SiteStats:
    """
    Combine pages; the first name seen for an email wins. Profiles (from the
    authors_file) override an email's name and add its url and avatar.
    """
    pages = {page.path: page for page in pages}
    authors: dict[str, Author] = {}
    for page in pages.values():
        for email, name in page.names.items():
            if email not in authors:
                authors[email] = Author(
                    **{"name": name, **profiles.get(email, {}), "email": email}
                )
    lines = {
        email: sum(page.lines.get(email, 0) for page in pages.values())
        for email in authors
    }
    return SiteStats(
        pages=pages,
        authors=authors,
        lines={email: n for email, n in lines.items() if n},
        total_lines=sum(page.total_lines for page in pages.values()),
    )


def contribution(scope: PageStats | SiteStats, email: str) -> float:
    """An author's share of the lines of a page or the site, between 0 and 1."""
    return scope.lines.get(email, 0) / scope.total_lines if scope.total_lines else 0.0


def rank_authors(
    scope: PageStats | SiteStats,
    site: SiteStats,
    *,
    by_contribution: bool = False,
    threshold: int = 0,
) -> list[Author]:
    """
    The authors with lines in scope, sorted by name or by descending contribution.

    Ties keep the order in which authors were first seen. Authors contributing
    less than threshold percent are left out; a sole author always has 100%.
    """
    authors = [site.authors[email] for email, n in scope.lines.items() if n]
    if by_contribution:
        authors.sort(key=lambda a: contribution(scope, a.email), reverse=True)
    else:
        authors.sort(key=lambda a: a.name)
    if threshold:
        authors = [
            a
            for a in authors
            if round(contribution(scope, a.email) * 100, 2) >= threshold
        ]
    return authors
