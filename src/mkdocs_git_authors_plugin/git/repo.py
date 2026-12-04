import re
from pathlib import Path
from typing import Any, Union, List

from mkdocs_git_authors_plugin.git.command import GitCommand

from mkdocs_git_authors_plugin.git.command import GitCommandError


class Repo(object):
    """
    Abstraction of a Git repository (i.e. the MkDocs project).
    """

    def __init__(self, path: Union[str, Path, None] = None) -> None:
        """
        Args:
            path: directory inside the repository.
                  Defaults to the current working directory.
        """
        self._root = self.find_repo_root(path)
        self._total_lines = 0

        # Store Commit, indexed by 40 char SHA
        self._commits = {}
        # Store Page objects, indexed by Path object
        self._pages = {}
        # Store Author objects, indexed by email
        self._authors = {}

    def add_total_lines(self, cnt: int = 1) -> None:
        """
        Add line(s) to the number of total lines in the repository.

        Args:
            number of lines to add, default: 1
        """
        self._total_lines += cnt

    def author(self, name, email: str):
        """Return an Author object identified by name and email.

        Note: authors are indexed by their lowercased email only,
        as emails are not case sensitive (see #59).
        If no Author object has yet been registered
        a new one is created using name and email.

        Args:
            name: author's full name
            email: author's email address.

        Returns:
            Author object
        """
        email = email.lower()
        if not self._authors.get(email, None):
            from .author import Author

            self._authors[email] = Author(self, name, email)
        return self._authors[email]

    def get_authors(self) -> List[Any]:
        """
        Sorted list of authors in the repository.

        Sorted by ascending name, or by descending contribution
        (see sort_by_contribution()). Authors below
        authorship_threshold_percent are left out.
        Authors without counted lines (e.g. ignored authors) are left out too.

        Args:

        Returns:
            List of Author objects
        """
        authors = sorted(
            [author for author in self._authors.values() if author.lines()],
            key=self._sort_key,
            reverse=self.sort_by_contribution(),
        )
        return self.filter_by_threshold(authors)

    def sort_by_contribution(self) -> bool:
        """
        Whether authors are sorted by contribution instead of by name.
        """
        return bool(
            self.config("show_line_count")
            or self.config("show_contribution")
            or self.config("sort_authors_by") == "contribution"
        )

    def filter_by_threshold(self, authors: List[Any], path=None) -> List[Any]:
        """
        Remove authors whose contribution is below authorship_threshold_percent.

        Args:
            authors: list of Author objects
            path: page path, or None for the contribution to the whole repository

        Returns:
            List of Author objects
        """
        threshold = self.config("authorship_threshold_percent")
        if threshold == 0 or len(authors) <= 1:
            return authors
        return [a for a in authors if round(a.contribution(path) * 100, 2) >= threshold]

    def config(self, key: str = "") -> Any:
        """
        Return the plugin configuration dictionary or a single config value.

        Args:
            key: lookup key or an empty string.
        """
        return self._config.get(key) if key else self._config

    @staticmethod
    def find_repo_root(path: Union[str, Path, None] = None) -> str:
        """
        Determine the root directory of the Git repository containing path.

        Raises a GitCommandError if path is not in a Git repository
        (or Git is not installed).

        Args:
            path: directory inside the repository, defaults to the current working directory

        Returns:
            path as a string
        """
        cmd = GitCommand("rev-parse", ["--show-toplevel"], cwd=path)
        cmd.run()
        stdout = cmd.stdout()
        assert stdout is not None
        return stdout[0]

    def get_commit(self, sha: str, **kwargs) -> Union[Any, None]:
        """
        Return the (cached) Commit object for given sha.

        Implicitly creates a new Commit object upon first request,
        which will trigger the git show processing.

        Args:
            40-byte SHA string

        Returns:
            Commit object
        """
        if not self._commits.get(sha):
            from .commit import Commit

            # Uncommitted lines have a null SHA and no commit message
            if self.config("add_co_authors") and sha != "0" * 40:
                kwargs["co_authors"] = self._get_co_authors(sha)
            else:
                kwargs["co_authors"] = []
            self._commits[sha] = Commit(self, sha, **kwargs)
        return self._commits.get(sha)

    def _get_co_authors(self, sha) -> List[Any]:
        """
        Return the co-authors listed in a commit's message.

        Reads the full message with an explicit format, so user git config
        (e.g. format.pretty) cannot hide the message body, and parses
        [co-author](https://docs.github.com/en/pull-requests/committing-changes-to-your-project/creating-and-editing-commits/creating-a-commit-with-multiple-authors)
        trailers like `Co-authored-by: John Doe <jdoe@john.com>`.

        Args:
            sha: the SHA of the commit to process

        Returns:
            List of co-authors (may include the commit author)
        """
        args = ["-1", "--format=%B", sha]
        cmd = GitCommand("log", args, cwd=self._root)
        cmd.run()

        co_authors = []
        for line in cmd.stdout():
            result = re.search(r"Co-authored-by: (.*) <(.*)>", line)
            if result is not None and result.group(1) != "" and result.group(2) != "":
                # Extract co-authors from the commit
                co_author = self.author(result.group(1), result.group(2))
                if co_author not in co_authors:
                    co_authors.append(co_author)
        return co_authors

    def page(self, path):
        """
        Return the (cached) Page object for given path.

        Implicitly creates a new Page object upon first request,
        which will trigger the git blame processing.

        Args:
            path: path (str or Path) to the page's markdown source.

        Returns:
            Page object
        """
        if isinstance(path, str):
            path = Path(path)
        if not self._pages.get(path):
            from .page import Page

            self._pages[path] = Page(self, path, self.config("strict"))
        return self._pages[path]

    def set_config(self, plugin_config) -> None:
        """
        Store the plugin configuration in the Repo instance.

        Args:
            - plugin_config: dictionary
        """
        self._config = plugin_config

    def _sort_key(self, author) -> Any:
        """
        Return a sort key for an author.

        Args:
            author: an Author object

        Returns:
            comparison key for the sorted() function,
        """
        key = "contribution" if self.sort_by_contribution() else "name"
        func = getattr(author, key)
        return func()

    def total_lines(self):
        """
        The total number of lines in the project's markdown files
        (as counted through git blame).

        Args:

        Returns:
            int total number of lines in the project's markdown files
        """
        return self._total_lines


class AbstractRepoObject(object):
    """
    Base class for objects that live with a repository context.
    """

    def __init__(self, repo: Repo) -> None:
        self._repo = repo

    def repo(self) -> Repo:
        """
        Return a reference to the Repo object.

        Args:

        Returns:
            Repo instance
        """
        return self._repo
