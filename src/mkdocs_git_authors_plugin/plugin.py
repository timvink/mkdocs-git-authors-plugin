import logging
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

from mkdocs.config.defaults import MkDocsConfig
from mkdocs.exceptions import PluginError
from mkdocs.livereload import LiveReloadServer
from mkdocs.plugins import BasePlugin, event_priority
from mkdocs.structure.files import File, Files
from mkdocs.structure.nav import Navigation
from mkdocs.structure.pages import Page
from mkdocs.utils.templates import TemplateContext

from mkdocs_git_authors_plugin import render
from mkdocs_git_authors_plugin.aggregate import page_stats, rank_authors, site_stats
from mkdocs_git_authors_plugin.authors_file import load_authors_file
from mkdocs_git_authors_plugin.ci import raise_ci_warnings
from mkdocs_git_authors_plugin.config import GitAuthorsPluginConfig
from mkdocs_git_authors_plugin.git import runner
from mkdocs_git_authors_plugin.git.porcelain import (
    UNCOMMITTED_SHA,
    parse_blame,
    parse_co_authors,
    synthetic_blame,
)
from mkdocs_git_authors_plugin.git.runner import GitError
from mkdocs_git_authors_plugin.model import Author, PageStats, SiteStats
from mkdocs_git_authors_plugin.paths import git_path, is_excluded, is_inside

logger = logging.getLogger("mkdocs.plugins")


class Fallback:
    """No git history is available: the tags are replaced with nothing."""


@dataclass
class BuildState:
    """What one build knows about the git repository."""

    root: Path
    ignore_revs: Path | None
    docs_dir: Path
    authors_file: Path | None = None
    profiles: dict[str, dict[str, str]] = field(default_factory=dict)
    """The authors_file's names, urls and avatars, by email."""
    edit_paths: dict[str, str] = field(default_factory=dict)
    """mkdocs-gen-files' edit paths, by src_uri."""
    site: SiteStats = field(default_factory=lambda: site_stats([]))
    co_authors: dict[tuple[Path, str], list[tuple[str, str]]] = field(
        default_factory=dict
    )
    """Co-authors by (repository root, commit SHA)."""


class GitAuthorsPlugin(BasePlugin[GitAuthorsPluginConfig]):
    def __init__(self) -> None:
        self.is_serve = False
        self._build: BuildState | Fallback | None = None

    def on_startup(
        self, command: Literal["build", "gh-deploy", "serve"], dirty: bool, **kwargs
    ) -> None:
        self.is_serve = command == "serve"

    def on_config(self, config: MkDocsConfig, **kwargs) -> MkDocsConfig:
        self._build = None
        if not self.config.enabled or (
            self.is_serve and not self.config.enabled_on_serve
        ):
            return config

        if (
            config.theme.name == "material"
            and self.config.show_contribution
            and not _overrides_material_source_file(config)
        ):
            logger.info(
                "[git-authors-plugin] The material theme renders page authors with its own"
                " template, which ignores 'show_contribution'. Override 'partials/source-file.html'"
                " to show contributions, see"
                " https://timvink.github.io/mkdocs-git-authors-plugin/usage.html#mkdocs-material-theme"
            )

        try:
            root = _find_repo_root(config.docs_dir)
        except GitError as e:
            if not self.config.fallback_to_empty:
                raise PluginError(f"[git-authors-plugin] {e}") from e
            (logger.warning if self.config.strict else logger.info)(
                "[git-authors-plugin] Unable to find a git directory and/or git is not installed."
                " Option 'fallback_to_empty' set to 'true': Falling back to empty authors list"
            )
            self._build = Fallback()
            return config

        # Absolute, as git runs in the repository root. Like MkDocs, keep symlinks.
        config_dir = Path(
            os.path.abspath(config.config_file_path or "mkdocs.yml")
        ).parent
        ignore_revs = None
        if self.config.ignore_commits:
            ignore_revs = config_dir / self.config.ignore_commits
            if not ignore_revs.is_file():
                raise PluginError(
                    f"[git-authors-plugin] The ignore_commits file '{ignore_revs}' does not exist."
                )
        authors_file, profiles = None, {}
        if self.config.authors_file:
            authors_file = config_dir / self.config.authors_file
            profiles = load_authors_file(authors_file)

        raise_ci_warnings(root)
        self._build = BuildState(
            root, ignore_revs, Path(config.docs_dir), authors_file, profiles
        )
        return config

    def on_serve(
        self, server: LiveReloadServer, *, config: MkDocsConfig, builder, **kwargs
    ) -> LiveReloadServer:
        """Rebuild when the ignore_commits or authors_file file changes."""
        if isinstance(build := self._build, BuildState):
            for path in (build.ignore_revs, build.authors_file):
                if path is not None:
                    server.watch(str(path))
        return server

    # Run after plugins that add, remove or replace files, such as mkdocs-gen-files
    @event_priority(-50)
    def on_nav(
        self, nav: Navigation, *, config: MkDocsConfig, files: Files, **kwargs
    ) -> Navigation:
        """
        Blame the final set of pages, so the site totals are complete before
        the first page event and every page event sees the same totals.
        """
        if not isinstance(build := self._build, BuildState):
            return nav

        if not is_inside(config.docs_dir, build.root):
            msg = (
                f"[git-authors-plugin] docs_dir '{config.docs_dir}' is not inside the git "
                f"repository '{build.root}', so page authors cannot be determined."
            )
            if "monorepo" in config.plugins:
                msg += (
                    " mkdocs-monorepo-plugin copies the docs to a temporary directory"
                    " without git history, which git-authors does not support."
                )
            (logger.warning if self.config.strict else logger.info)(msg)
            self._build = Fallback()
            return nav

        build.docs_dir = Path(config.docs_dir)
        # mkdocs-gen-files keeps the paths given to `set_edit_path` on its plugin,
        # and removes them in its on_page_content
        build.edit_paths = dict(
            getattr(config.plugins.get("gen-files"), "_edit_paths", None) or {}
        )
        pages: dict[Path, PageStats] = {}
        for file in files:
            if is_excluded(file.src_path, self.config.exclude):
                continue
            path = git_path(file, build.docs_dir, build.root, build.edit_paths)
            if path is None:
                logger.debug(
                    f"[git-authors-plugin] The file {file.src_path} is generated or in memory and has no git history."
                )
            elif file.is_documentation_page() and path not in pages:
                pages[path] = self._page_stats(path, build)
        build.site = site_stats(pages.values(), build.profiles)
        return nav

    # After mkdocs-material's meta plugin (50), so .meta.yml values are kept, and
    # before plugins that render page.meta in Markdown, such as mkdocs-macros-plugin (0)
    @event_priority(25)
    def on_page_markdown(
        self, markdown: str, *, page: Page, config: MkDocsConfig, files: Files, **kwargs
    ) -> str:
        """Add git_authors and git_authors_names to page.meta, unless it has them already."""
        match self._build:
            case None:
                return markdown
            case _ if not self.config.add_page_meta or is_excluded(
                page.file.src_path, self.config.exclude
            ):
                return markdown
            case Fallback():
                authors = []
            case BuildState() as build:
                stats, ranked = self._page_authors(page.file, build)
                authors = render.authors_to_dicts(ranked, stats, build.site, self.config)
        page.meta.setdefault("git_authors", authors)
        page.meta.setdefault("git_authors_names", ", ".join(a["name"] for a in authors))
        return markdown

    def on_page_content(
        self, html: str, *, page: Page, config: MkDocsConfig, files: Files, **kwargs
    ) -> str:
        """Replace the {{ git_page_authors }} and {{ git_site_authors }} tags in the page's HTML."""
        match self._build:
            case None:
                return html
            # Excluded pages keep the tags, e.g. to document them
            case _ if is_excluded(page.file.src_path, self.config.exclude):
                return html
            case Fallback():
                return render.replace_tags(html, "", "")
            case BuildState() as build:
                stats, page_authors = self._page_authors(page.file, build)
                page_html = (
                    ""
                    if stats is None
                    else render.page_authors_html(page_authors, stats, self.config)
                )
                site_html = render.site_authors_html(
                    self._rank(build.site, build.site), build.site, self.config
                )
                return render.replace_tags(html, page_html, site_html)

    def on_page_context(
        self,
        context: TemplateContext,
        *,
        page: Page,
        config: MkDocsConfig,
        nav: Navigation,
        **kwargs,
    ) -> TemplateContext:
        """Add git_info, git_page_authors and git_site_authors to the page's template context."""
        if not isinstance(build := self._build, BuildState) or is_excluded(
            page.file.src_path, self.config.exclude
        ):
            return context

        stats, page_authors = self._page_authors(page.file, build)
        site_authors = self._rank(build.site, build.site)
        context["git_info"] = {
            "page_authors": render.authors_to_dicts(
                page_authors, stats, build.site, self.config
            ),
            "site_authors": render.authors_to_dicts(
                site_authors, stats, build.site, self.config
            ),
        }
        context["git_page_authors"] = (
            ""
            if stats is None
            else render.page_authors_html(page_authors, stats, self.config)
        )
        context["git_site_authors"] = render.site_authors_html(
            site_authors, build.site, self.config
        )
        return context

    def _page_authors(
        self, file: File, build: BuildState
    ) -> tuple[PageStats | None, list[Author]]:
        """The file's stats and its authors in display order."""
        stats = self._page(file, build)
        return stats, [] if stats is None else self._rank(stats, build.site)

    def _page(self, file: File, build: BuildState) -> PageStats | None:
        """The stats of the file with file's git history, if it was blamed in on_nav."""
        path = git_path(file, build.docs_dir, build.root, build.edit_paths)
        return None if path is None else build.site.pages.get(path)

    def _page_stats(self, path: Path, build: BuildState) -> PageStats:
        try:
            output = runner.blame(
                path,
                cwd=build.root,
                ignore_revs=build.ignore_revs,
                copy_detection=self.config.copy_detection,
            )
            lines = parse_blame(output)
        except GitError:
            if runner.is_untracked_new(path, cwd=build.root):
                now = datetime.now().astimezone().replace(microsecond=0)
                lines = synthetic_blame(
                    path.read_text(encoding="utf-8", errors="replace"), now
                )
            else:
                (logger.warning if self.config.strict else logger.info)(
                    f"[git-authors-plugin] {path} has not been committed yet. Lines are not counted"
                )
                lines = []

        co_authors = {}
        if self.config.add_co_authors:
            for sha in {line.sha for line in lines} - {UNCOMMITTED_SHA}:
                key = (build.root, sha)
                if key not in build.co_authors:
                    build.co_authors[key] = parse_co_authors(
                        runner.commit_message(sha, cwd=build.root)
                    )
                co_authors[sha] = build.co_authors[key]
        return page_stats(
            path,
            lines,
            co_authors,
            ignore_authors=self.config.ignore_authors,
            count_empty_lines=self.config.count_empty_lines,
        )

    def _rank(self, scope: PageStats | SiteStats, site: SiteStats) -> list[Author]:
        return rank_authors(
            scope,
            site,
            by_contribution=bool(
                self.config.show_line_count
                or self.config.show_contribution
                or self.config.sort_authors_by == "contribution"
            ),
            threshold=self.config.authorship_threshold_percent,
        )


def _find_repo_root(docs_dir: str) -> Path:
    """
    The repository containing docs_dir, which may have its own .git (#43), or else
    the working directory's, e.g. when another plugin (like mkdocs-monorepo-plugin)
    moved docs_dir outside the repository.
    """
    error = GitError(f"Unable to find a git repository for {docs_dir}")
    for path in (docs_dir, os.getcwd()):
        if os.path.isdir(path):
            try:
                return runner.repo_root(Path(path))
            except GitError as e:
                error = e
    raise error


def _overrides_material_source_file(config: MkDocsConfig) -> bool:
    """Whether a custom_dir overrides material's partials/source-file.html."""
    return any(
        (Path(theme_dir) / "partials" / "source-file.html").exists()
        and Path(theme_dir).parent.name != "material"
        for theme_dir in config.theme.dirs
    )
