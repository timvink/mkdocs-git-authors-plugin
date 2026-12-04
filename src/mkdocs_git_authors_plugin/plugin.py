import logging
import os
import string
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import partial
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
from mkdocs_git_authors_plugin.cache import assigns_filter, attributes_files, file_key
from mkdocs_git_authors_plugin.ci import raise_ci_warnings
from mkdocs_git_authors_plugin.config import GitAuthorsPluginConfig
from mkdocs_git_authors_plugin.git import runner
from mkdocs_git_authors_plugin.git.porcelain import (
    BlameLine,
    is_uncommitted,
    parse_blame,
    parse_co_authors,
    synthetic_blame,
)
from mkdocs_git_authors_plugin.git.runner import GitError
from mkdocs_git_authors_plugin.model import Author, PageStats, SiteStats
from mkdocs_git_authors_plugin.paths import (
    git_path,
    is_excluded,
    is_inside,
    nested_repository,
)

logger = logging.getLogger("mkdocs.plugins")


class Fallback:
    """No git history is available: the tags are replaced with nothing."""


@dataclass
class Repo:
    """A repository with pages: the main one, or a submodule or other nested repository."""

    root: Path
    fingerprint: tuple = ()
    """Repository-wide inputs of `git blame` output and commit messages."""
    blame_key: tuple = ()
    """What `git blame` output depends on, besides the blamed file and its attributes."""
    replace_refs: str = ""
    attributes: tuple[Path, ...] = ()
    """Attributes files outside the work tree."""
    ignore_revs: Path | tuple[str, ...] | None = None
    """The ignore_commits file, or its hashes when it also has hashes of another length."""
    use_cache: bool = True
    """False when attributes assign a filter driver, whose output cannot be tracked."""


@dataclass
class BuildState:
    """What one build knows about the git repositories."""

    root: Path
    """The main repository, which contains docs_dir."""
    ignore_revs: Path | None
    docs_dir: Path
    authors_file: Path | None = None
    profiles: dict[str, dict[str, str]] = field(default_factory=dict)
    """The authors_file's names, urls and avatars, by email."""
    edit_paths: dict[str, str] = field(default_factory=dict)
    """mkdocs-gen-files' edit paths, by src_uri."""
    site: SiteStats = field(default_factory=lambda: site_stats([]))
    now: datetime = field(default_factory=lambda: _now())
    """The date of uncommitted lines, the same for all pages of a build."""
    repos: dict[Path, Repo] = field(default_factory=dict)
    """The repository of each blamed path."""
    co_author_keys: set[tuple] = field(default_factory=set)
    """The co-author cache keys used in this build."""


@dataclass(frozen=True, slots=True)
class _Blame:
    output: str | None
    """`git blame` output, or None when blame failed."""
    untracked_new: bool = False


class GitAuthorsPlugin(BasePlugin[GitAuthorsPluginConfig]):
    def __init__(self) -> None:
        self.is_serve = False
        self._build: BuildState | Fallback | None = None
        # Kept across `mkdocs serve` rebuilds, as MkDocs keeps plugins with on_startup
        self._blame_cache: dict[Path, tuple[tuple, str]] = {}
        """`git blame` output and the key it is valid for, by path."""
        self._co_authors: dict[tuple, list[tuple[str, str]]] = {}
        """Co-authors by (fingerprint of the commit's repository, commit SHA)."""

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
        build.site = self._site_stats(files, build)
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
                authors = render.authors_to_dicts(
                    ranked, stats, build.site, self.config
                )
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

    def _site_stats(self, files: Iterable[File], build: BuildState) -> SiteStats:
        """Blame all documentation pages in files that are not excluded."""
        build.now = _now()
        build.co_author_keys = set()
        paths: dict[Path, None] = {}
        for file in files:
            if is_excluded(file.src_path, self.config.exclude):
                continue
            path = git_path(file, build.docs_dir, build.root, build.edit_paths)
            if path is None:
                logger.debug(
                    f"[git-authors-plugin] The file {file.src_path} is generated or in memory and has no git history."
                )
            elif file.is_documentation_page():
                paths[path] = None
        build.repos = self._repos(paths, build)
        pages = self._pages_stats(list(paths), build)
        # Forget pages and commits that are no longer in the site
        self._blame_cache = {
            path: self._blame_cache[path] for path in paths if path in self._blame_cache
        }
        self._co_authors = {
            key: self._co_authors[key]
            for key in build.co_author_keys
            if key in self._co_authors
        }
        return site_stats(pages, build.profiles)

    def _repos(self, paths: Iterable[Path], build: BuildState) -> dict[Path, Repo]:
        """
        The repository of each path: the main one, or the submodule or other
        nested repository it is in, so git sees the file's own history.
        """
        roots: dict[Path, Path | None] = {}
        """The repository root of each directory with a .git entry; None if git rejects it."""
        repos: dict[Path, Repo] = {}
        result = {}
        for path in paths:
            root, below = None, path
            # Past broken .git entries, up to the main repository
            while root is None and (nested := nested_repository(below, build.root)):
                if nested not in roots:
                    try:
                        roots[nested] = runner.repo_root(nested)
                    except GitError:
                        roots[nested] = None
                root, below = roots[nested], nested
            root = root or build.root
            if root not in repos:
                repos[root] = Repo(root)
                self._update_keys(repos[root], build)
            result[path] = repos[root]
        return result

    def _pages_stats(self, paths: Sequence[Path], build: BuildState) -> list[PageStats]:
        """
        Blame paths, running git in parallel, and count their lines in order.
        Blame output is reused while the file, its attributes and its
        repository's blame_key are unchanged.
        """
        repos = {build.repos[path].root: build.repos[path] for path in paths}
        attributes = {
            path: attributes_files(path, build.repos[path].root) for path in paths
        }
        for repo in repos.values():
            repo.use_cache = not assigns_filter(
                {
                    *repo.attributes,
                    *(
                        a
                        for p in paths
                        if build.repos[p] is repo
                        for a in attributes[p]
                    ),
                }
            )
        keys = {
            path: _page_key(path, attributes[path], build.repos[path].blame_key)
            for path in paths
        }
        blames = {
            path: _Blame(cached[1])
            for path in paths
            if build.repos[path].use_cache
            and (cached := self._blame_cache.get(path))
            and cached[0] == keys[path]
        }
        missing = [path for path in paths if path not in blames]
        blame = partial(
            _run_blame, build=build, copy_detection=self.config.copy_detection
        )
        blames |= zip(missing, self._map(blame, missing))
        if cacheable := [path for path in missing if build.repos[path].use_cache]:
            # Only store output if nothing changed while git ran
            blame_keys = {
                root: self._keys(root, runner.repo_state(root), build.ignore_revs)[1]
                for root in {build.repos[path].root: None for path in cacheable}
            }
            for path in cacheable:
                blame_key = blame_keys[build.repos[path].root]
                if (
                    blames[path].output is not None
                    and keys[path][0] is not None
                    and _page_key(path, attributes[path], blame_key) == keys[path]
                ):
                    self._blame_cache[path] = (keys[path], blames[path].output)

        lines = {path: self._blame_lines(path, blames[path], build) for path in paths}
        # By repository, as each submodule has its own commits
        co_authors: dict[Path, dict[str, list[tuple[str, str]]]] = {}
        if self.config.add_co_authors:
            shas: dict[Path, set[str]] = {root: set() for root in repos}
            for path in paths:
                shas[build.repos[path].root].update(
                    line.sha for line in lines[path] if not is_uncommitted(line.sha)
                )
            co_authors = {
                root: self._load_co_authors(shas[root], repo, build)
                for root, repo in repos.items()
            }
        return [
            page_stats(
                path,
                lines[path],
                co_authors.get(build.repos[path].root, {}),
                ignore_authors=self.config.ignore_authors,
                count_empty_lines=self.config.count_empty_lines,
            )
            for path in paths
        ]

    def _update_keys(self, repo: Repo, build: BuildState) -> None:
        state = runner.repo_state(repo.root)
        repo.replace_refs = state.replace_refs
        repo.attributes = state.attributes
        repo.ignore_revs = _ignore_revs(build.ignore_revs, state.hash_length)
        repo.fingerprint, repo.blame_key = self._keys(
            repo.root, state, build.ignore_revs
        )

    def _keys(
        self, root: Path, state: runner.RepoState, ignore_revs: Path | None
    ) -> tuple[tuple, tuple]:
        """The repository fingerprint, and the key of blame output without the page."""
        fingerprint = (
            root,
            state.config,
            state.mailmap_blob,
            state.replace_refs,
            tuple(
                (file, file_key(file))
                for file in (root / ".mailmap", *state.attributes)
            ),
        )
        files = (*state.files, ignore_revs) if ignore_revs else state.files
        blame_key = (
            fingerprint,
            state.head,
            state.index,
            self.config.copy_detection,
            ignore_revs,
            tuple((file, file_key(file)) for file in files),
        )
        return fingerprint, blame_key

    def _map(self, fn: Callable[[Path], _Blame], items: Sequence[Path]) -> list[_Blame]:
        if not self.config.enable_parallel_processing or len(items) < 2:
            return [fn(item) for item in items]
        workers = min(len(items), 32, (os.cpu_count() or 1) + 4)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(fn, items))

    def _blame_lines(
        self, path: Path, blame: _Blame, build: BuildState
    ) -> list[BlameLine]:
        if blame.output is not None:
            # git dates uncommitted lines when it runs: use one date per build
            return [
                replace(line, when=build.now) if is_uncommitted(line.sha) else line
                for line in parse_blame(blame.output)
            ]
        if blame.untracked_new:
            return synthetic_blame(
                path.read_text(encoding="utf-8", errors="replace"), build.now
            )
        (logger.warning if self.config.strict else logger.info)(
            f"[git-authors-plugin] {path} has not been committed yet. Lines are not counted"
        )
        return []

    def _load_co_authors(
        self, shas: set[str], repo: Repo, build: BuildState
    ) -> dict[str, list[tuple[str, str]]]:
        """The co-authors of each commit in repo, reading all unknown commit messages at once."""
        keys = {sha: (repo.fingerprint, sha) for sha in shas}
        build.co_author_keys.update(keys.values())
        co_authors = {
            sha: self._co_authors[key]
            for sha, key in keys.items()
            if key in self._co_authors
        }
        if missing := shas - co_authors.keys():
            messages = runner.commit_messages(missing, cwd=repo.root)
            # Messages read while replaced commits changed may be outdated
            store = runner.replace_refs(repo.root) == repo.replace_refs
            for sha in sorted(missing):
                if sha not in messages:
                    (logger.warning if self.config.strict else logger.info)(
                        f"[git-authors-plugin] Commit {sha} was not found, so its co-authors are not counted"
                    )
                    co_authors[sha] = []
                    continue
                co_authors[sha] = parse_co_authors(messages[sha])
                if store:
                    self._co_authors[keys[sha]] = co_authors[sha]
        return co_authors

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


def _run_blame(path: Path, *, build: BuildState, copy_detection: int) -> _Blame:
    """Run git for one page in its own repository; safe to call from several threads."""
    repo = build.repos[path]
    try:
        return _Blame(
            runner.blame(
                path,
                cwd=repo.root,
                ignore_revs=repo.ignore_revs,
                copy_detection=copy_detection,
            )
        )
    except GitError:
        return _Blame(None, runner.is_untracked_new(path, cwd=repo.root))


def _ignore_revs(file: Path | None, hash_length: int) -> Path | tuple[str, ...] | None:
    """
    The ignore_commits file for a repository with hashes of hash_length. git
    skips unknown hashes, but rejects those of another length (SHA-1 or
    SHA-256): then leave them out and return the other hashes.
    """
    if file is None:
        return None
    lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
    revs = [rev for line in lines if (rev := line.split("#")[0].strip())]
    other = 64 if hash_length == 40 else 40
    kept = tuple(
        rev
        for rev in revs
        if not (len(rev) == other and all(c in string.hexdigits for c in rev))
    )
    return file if len(kept) == len(revs) else kept


def _page_key(path: Path, attributes: Sequence[Path], blame_key: tuple) -> tuple:
    return (
        file_key(path),
        tuple((file, file_key(file)) for file in attributes),
        blame_key,
    )


def _now() -> datetime:
    return datetime.now().astimezone().replace(microsecond=0)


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
