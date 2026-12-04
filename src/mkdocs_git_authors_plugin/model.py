"""Authors and their line counts per page and for the whole site."""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Author:
    name: str
    email: str
    """Lowercased, as authors are identified by email (#59)."""
    url: str | None = None
    avatar: str | None = None


@dataclass(slots=True)
class PageStats:
    """The lines credited to each author email on a page."""

    path: Path
    total_lines: int = 0
    lines: dict[str, int] = field(default_factory=dict)
    """Lines per email, in the order authors were first credited."""
    last: dict[str, datetime] = field(default_factory=dict)
    """Date of each author's latest credited line."""
    names: dict[str, str] = field(default_factory=dict)
    """The first name seen for each email, in the order git reported them."""


@dataclass(frozen=True, slots=True)
class SiteStats:
    pages: dict[Path, PageStats]
    authors: dict[str, Author]
    """Authors by email, in the order they were first seen."""
    lines: dict[str, int]
    """Lines per email over all pages, for authors with lines only."""
    total_lines: int
