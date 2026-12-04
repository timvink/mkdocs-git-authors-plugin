"""Shared fixtures: an isolated git environment, a git repository factory and plugin runners."""

import os
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner
from mkdocs.__main__ import build_command
from mkdocs.config.defaults import MkDocsConfig
from mkdocs.structure.files import File, Files, get_files
from mkdocs.structure.pages import Page

from mkdocs_git_authors_plugin.git import runner
from mkdocs_git_authors_plugin.plugin import GitAuthorsPlugin

TESTS_DIR = Path(__file__).parent
BASE_DATE = datetime(2024, 1, 1, 12, tzinfo=timezone(timedelta(hours=1)))
CI_ENV_VARS = (
    "CI",
    "GITHUB_ACTIONS",
    "GITLAB_CI",
    "BITBUCKET_BUILD_NUMBER",
    "TF_BUILD",
)
GIT_ENV_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")


def _git_date(dt: datetime) -> str:
    """git's internal date format, which GitPython reads too."""
    return f"{int(dt.timestamp())} {dt.strftime('%z')}"


@pytest.fixture(autouse=True)
def isolated_git(tmp_path, tmp_path_factory, monkeypatch):
    """Run git without the developer's config, enclosing repositories or CI variables."""
    home = tmp_path_factory.mktemp("home")
    (home / ".gitconfig").touch()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Committer")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "committer@abc.com")
    monkeypatch.setenv("GIT_AUTHOR_DATE", _git_date(BASE_DATE))
    monkeypatch.setenv("GIT_COMMITTER_DATE", _git_date(BASE_DATE))
    for var in GIT_ENV_VARS + CI_ENV_VARS:
        monkeypatch.delenv(var, raising=False)


@dataclass
class GitRepo:
    """A git repository in a temporary directory; each commit is one day after the previous."""

    root: Path
    dates: list[datetime] = field(default_factory=list)

    @classmethod
    def init(cls, root: Path) -> "GitRepo":
        root.mkdir(parents=True, exist_ok=True)
        repo = cls(root)
        repo.git("-c", "init.defaultBranch=main", "init", "-q")
        return repo

    def git(self, *args: str, **env: str) -> str:
        return subprocess.run(
            ["git", *args],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, **env},
        ).stdout

    def write(self, path: str, content: str | bytes, mode: str = "w") -> Path:
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, str):
            content = content.encode()
        with open(file, mode.replace("b", "") + "b") as f:
            f.write(content)
        return file

    def commit(
        self,
        path: str | None = None,
        content: str | bytes = "",
        *,
        author: str = "Tim <tim@abc.com>",
        message: str = "commit",
        co_authors: tuple[str, ...] = (),
        mode: str = "a",
    ) -> str:
        """Write content to path (if given), stage everything and commit it."""
        if path is not None:
            self.write(path, content, mode)
        self.git("add", "-A")
        if co_authors:
            message += "\n\n" + "\n".join(f"Co-authored-by: {c}" for c in co_authors)
        self.dates.append(BASE_DATE + timedelta(days=len(self.dates)))
        date = _git_date(self.dates[-1])
        self.git(
            "commit",
            "-q",
            "--allow-empty",
            f"--author={author}",
            "-m",
            message,
            GIT_AUTHOR_DATE=date,
            GIT_COMMITTER_DATE=date,
        )
        return self.git("rev-parse", "HEAD").strip()

    def shallow_clone(self, dest: Path, depth: int = 1) -> Path:
        # --depth only works for file:// URLs
        self.git("clone", "-q", "--depth", str(depth), self.root.as_uri(), str(dest))
        return dest


@pytest.fixture
def init_repo():
    return GitRepo.init


@pytest.fixture
def git_repo(tmp_path, monkeypatch) -> GitRepo:
    """An empty repository in tmp_path, which is also the working directory."""
    monkeypatch.chdir(tmp_path)
    return GitRepo.init(tmp_path)


def _make_plugin(**options) -> GitAuthorsPlugin:
    plugin = GitAuthorsPlugin()
    errors, warnings = plugin.load_config(options)
    assert errors == [] and warnings == []
    return plugin


def _mkdocs_config(project: Path, **options) -> MkDocsConfig:
    (project / "docs").mkdir(exist_ok=True)
    config = MkDocsConfig(config_file_path=str(project / "mkdocs.yml"))
    config.load_dict({"site_name": "test", **options})
    errors, _ = config.validate()
    assert errors == []
    return config


def generated_file(
    src_uri: str, content: str, generated_by: str | None = "some-plugin"
) -> File:
    """A file that only exists in memory, as plugins like mkdocs-gen-files create."""
    file = File(src_uri, src_dir=None, dest_dir="site", use_directory_urls=True)
    file.content_string = content
    file.generated_by = generated_by
    return file


@dataclass
class Rendered:
    html: str
    context: dict
    meta: dict


@dataclass
class PluginRun:
    plugin: GitAuthorsPlugin
    pages: dict[str, Rendered]
    """By src_uri."""


def _run_plugin(
    project: Path,
    *,
    plugin: GitAuthorsPlugin | None = None,
    command: str = "build",
    files: Files | None = None,
    plugins: dict | None = None,
    other_on_files: Callable[[Files], None] | None = None,
    **options,
) -> PluginRun:
    """
    Run the plugin events in MkDocs' order on project/docs, or on files: the
    Markdown and content events of all pages, then the context events of all pages.
    other_on_files acts like another plugin's on_files.
    The HTML passed to on_page_content is the page's Markdown, without front matter.
    """
    plugin = plugin or _make_plugin(**options)
    config = _mkdocs_config(project)
    config.plugins.update(plugins or {})
    plugin.on_startup(command=command, dirty=False)
    config = plugin.on_config(config) or config
    files = files if files is not None else get_files(config)
    if other_on_files:
        other_on_files(files)
    plugin.on_nav(None, config=config, files=files)
    populated = []
    for file in files.documentation_pages():
        page = Page(None, file, config)
        page.read_source(config)
        markdown = plugin.on_page_markdown(
            page.markdown, page=page, config=config, files=files
        )
        html = plugin.on_page_content(markdown, page=page, config=config, files=files)
        populated.append((page, html))
    pages = {}
    for page, html in populated:
        context = plugin.on_page_context({}, page=page, config=config, nav=None)
        pages[page.file.src_uri] = Rendered(html, context, page.meta)
    return PluginRun(plugin, pages)


@pytest.fixture
def make_plugin():
    """Create a plugin with validated options."""
    return _make_plugin


@pytest.fixture
def mkdocs_config():
    """Create a validated MkDocs config for a project directory."""
    return _mkdocs_config


@pytest.fixture
def make_generated_file():
    return generated_file


@pytest.fixture
def run_plugin():
    return _run_plugin


@pytest.fixture
def build(tmp_path_factory):
    """Run `mkdocs build` for a config file and return the site directory and the output."""

    def _build(config_file: Path) -> tuple[Path, str]:
        site = tmp_path_factory.mktemp("site")
        result = CliRunner().invoke(
            build_command, ["--config-file", str(config_file), "--site-dir", str(site)]
        )
        assert result.exit_code == 0, result.output
        return site, result.output

    return _build


@pytest.fixture
def write_mkdocs_yml():
    def _write(project: Path, **config) -> Path:
        path = project / "mkdocs.yml"
        path.write_text(yaml.safe_dump({"site_name": "test", **config}))
        return path

    return _write


@pytest.fixture
def fixture_site(git_repo) -> GitRepo:
    """tests/fixture_site/docs committed by known authors."""
    shutil.copytree(TESTS_DIR / "fixture_site" / "docs", git_repo.root / "docs")
    git_repo.commit(author="Tim Vink <vinktim@gmail.com>", message="add docs")
    git_repo.commit(
        "docs/page_with_tag.md", "\nJane's line\n", author="Jane Doe <jane@abc.com>"
    )
    git_repo.commit(
        "docs/page_with_co_authors.md",
        "\nPaired line\n",
        author="Tim Vink <vinktim@gmail.com>",
        co_authors=("John Doe <jdoe@john.com>",),
    )
    return git_repo


@pytest.fixture
def add_submodule(tmp_path_factory):
    """
    Add a submodule at path in repo, from a new repository with a commit per
    (file, content, author) in commits; return the submodule's checkout.
    """

    def _add(repo: GitRepo, path: str, commits: list[tuple[str, str, str]]) -> GitRepo:
        origin = GitRepo.init(tmp_path_factory.mktemp("origin"))
        for file, content, author in commits:
            origin.commit(file, content, author=author)
        repo.git(
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "add",
            "-q",
            str(origin.root),
            path,
        )
        repo.commit(message="add submodule")
        return GitRepo(repo.root / path)

    return _add


@pytest.fixture
def git_calls(monkeypatch):
    """Count the pages blamed and the commit message lookups; take() returns and resets them."""
    calls = {"blame": [], "log": 0}
    blame, commit_messages = runner.blame, runner.commit_messages

    def spy_blame(file, **kwargs):
        calls["blame"].append(file.name)
        return blame(file, **kwargs)

    def spy_commit_messages(shas, **kwargs):
        calls["log"] += 1
        return commit_messages(shas, **kwargs)

    monkeypatch.setattr(runner, "blame", spy_blame)
    monkeypatch.setattr(runner, "commit_messages", spy_commit_messages)

    def take():
        taken = sorted(calls["blame"]), calls["log"]
        calls["blame"].clear()
        calls["log"] = 0
        return taken

    return take
