import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, List

from mkdocs_git_authors_plugin.git.command import GitCommand, GitCommandError
from mkdocs_git_authors_plugin.git.repo import AbstractRepoObject, Repo

logger = logging.getLogger("mkdocs.plugins")


class Page(AbstractRepoObject):
    """
    Results of git blame for a given file.

    Stores a list of tuples with a reference to a
    Commit object and a list of consecutive lines
    modified by that commit.
    """

    def __init__(self, repo: Repo, path: Path, strict: bool) -> None:
        """
        Instantiate a Page object

        Args:
            repo: Reference to the global Repo instance
            path: Absolute path to the page's Markdown file
        """
        super().__init__(repo)
        self._path = path
        self._sorted = False
        self._total_lines = 0
        self._authors: List[dict] = list()
        self._strict = strict

        try:
            self._process_git_blame()
        except GitCommandError:
            if self._is_new_file():
                self._process_new_file()
            elif self._strict:
                logger.warning(
                    f"[git-authors-plugin] {path} has not been committed yet. Lines are not counted"
                )
            else:
                logger.info(
                    f"[git-authors-plugin] {path} has not been committed yet. Lines are not counted"
                )

    def add_total_lines(self, cnt: int = 1) -> None:
        """
        Add line(s) to the count of total lines for the page.

        Arg:
            cnt: number of lines to add. Default: 1
        """
        self._total_lines += cnt

    def get_authors(self) -> List[dict]:
        """
        Return a sorted list of authors for the page

        The list is sorted once upon first request.
        Sorting is done by author name or contribution.

        Args:

        Returns:
            sorted list with Author objects
        """
        if not self._sorted:
            repo = self.repo()
            self._authors = repo.filter_by_threshold(
                sorted(
                    self._authors,
                    key=self._sort_key,
                    reverse=repo.sort_by_contribution(),
                ),
                self._path,
            )
            self._sorted = True
        return self._authors

    def _process_git_blame(self) -> None:
        """
        Execute git blame and parse the results.

        This retrieves all data we need, also for the Commit object.
        Each line will be associated with a Commit object and counted
        to its author's "account".
        Whether empty lines are counted is determined by the
        count_empty_lines configuration option.

        git blame --porcelain will produce output like the following
        for each line in a file:

        When a commit is first seen in that file:
            30ed8daf1c48e4a7302de23b6ed262ab13122d31 1 2 1
            author John Doe
            author-mail <j.doe@example.com>
            author-time 1580742131
            author-tz +0100
            committer John Doe
            committer-mail <j.doe@example.com>
            committer-time 1580742131
            summary Fancy commit message title
            filename home/docs/README.md
                    line content (indicated by TAB. May be empty after that)

        When a commit has already been seen *in that file*:
            82a3e5021b7131e31fc5b110194a77ebee907955 4 5
                    line content

        In this case the metadata is not repeated, but it is guaranteed that
        a Commit object with that SHA has already been created so we don't
        need that information anymore.

        When a line has not been committed yet:
            0000000000000000000000000000000000000000 1 1 1
            author Not Committed Yet
            author-mail <not.committed.yet>
            author-time 1583342617
            author-tz +0100
            committer Not Committed Yet
            committer-mail <not.committed.yet>
            committer-time 1583342617
            committer-tz +0100
            summary Version of books/main/docs/index.md from books/main/docs/index.md
            previous 1f0c3455841488fe0f010e5f56226026b5c5d0b3 books/main/docs/index.md
            filename books/main/docs/index.md
                    uncommitted line content

        In this case exactly one Commit object with the special SHA and fake
        author will be created and counted.

        Args:
            ---
        Returns:
            --- (this method works through side effects)
        """

        args = []
        if self.repo().config("ignore_commits"):
            args.append("--ignore-revs-file")
            args.append(self.repo().config("ignore_commits"))
        args.append("--porcelain")
        args.append("-w")  # Ignore whitespace changes
        # Attribute lines moved or copied from other files to their original authors
        args.extend(["-C"] * (self.repo().config("copy_detection") or 0))
        args.append(str(self._path))
        cmd = GitCommand("blame", args, cwd=self.repo()._root)
        cmd.run()
        self._process_blame_lines(cmd.stdout())

    def _is_new_file(self) -> bool:
        """
        Whether the page is a file git would track but that is not in HEAD yet,
        i.e. untracked (and not ignored), or staged in a repository without commits.
        """
        if self._path is None or not self._path.is_file():
            return False
        root = self.repo()._root
        args = ["--others", "--exclude-standard", str(self._path)]
        try:
            GitCommand("rev-parse", ["--verify", "-q", "HEAD"], cwd=root).run()
        except GitCommandError:
            # Without commits, staged files are not in HEAD either
            args.insert(0, "--cached")
        cmd = GitCommand("ls-files", args, cwd=root)
        try:
            cmd.run()
        except GitCommandError:
            return False
        return cmd.stdout() != [""]

    def _process_new_file(self) -> None:
        """
        Attribute all lines of a new file to 'Not Committed Yet',
        as git blame does for uncommitted lines in a committed file.
        """
        lines = [
            "0" * 40,
            "author Not Committed Yet",
            "author-mail <not.committed.yet>",
            f"author-time {int(datetime.now().timestamp())}",
            f"author-tz {datetime.now().astimezone().strftime('%z')}",
            "summary Not committed yet",
        ]
        content = self._path.read_text(encoding="utf-8", errors="replace")
        # Split on newlines only, like git does
        content_lines = content.split("\n")
        if content_lines[-1] == "":
            content_lines.pop()
        lines.extend("\t" + line for line in content_lines)
        self._process_blame_lines(lines)

    def _process_blame_lines(self, lines: List[str]) -> None:
        """
        Count the lines of git blame --porcelain output towards their authors.
        """
        re_sha = re.compile(r"^\w{40}")
        # Emails are compared lowercased, see Repo.author()
        ignore_authors = [e.lower() for e in self.repo().config("ignore_authors")]
        commit_data = {}
        for line in lines:
            key = line.split(" ")[0]
            m = re_sha.match(key)
            if m:
                commit_data = {"sha": key}
            elif key in [
                "author",
                "author-mail",
                "author-time",
                "author-tz",
                "summary",
            ]:
                commit_data[key] = line[len(key) + 1 :]
            elif line.startswith("\t"):
                # assign the line to a commit
                # and create the Commit object if necessary
                commit = self.repo().get_commit(
                    commit_data.get("sha"),
                    # The following values are guaranteed to be present
                    # when a commit is seen for the first time,
                    # so they can be used for creating a Commit object.
                    author_name=commit_data.get("author"),
                    author_email=commit_data.get("author-mail"),
                    author_time=commit_data.get("author-time"),
                    author_tz=commit_data.get("author-tz"),
                    summary=commit_data.get("summary"),
                )
                # Whitespace-only lines (including a CRLF line's "\r") are empty
                if line[1:].strip() or self.repo().config("count_empty_lines"):
                    if commit.author().email() not in ignore_authors:
                        author = commit.author()
                        if author not in self._authors:
                            self._authors.append(author)
                        author.add_lines(self, commit)
                        self.add_total_lines()
                        self.repo().add_total_lines()
                    # Process co-authors if present
                    for co_author in commit.co_authors():
                        # Create the co-author
                        if (
                            co_author.email() not in ignore_authors
                            and co_author.email() != commit.author().email()
                        ):
                            if co_author not in self._authors:
                                self._authors.append(co_author)
                            co_author.add_lines(self, commit)

    def path(self) -> Path:
        """
        The path to the markdown file.

        Args:

        Returns:
            Absolute path as Path object.
        """
        return self._path

    def _sort_key(self, author) -> Any:
        """
        Return a sort key for an author.

        Args:
            author: an Author object

        Returns:
            comparison key for the sorted() function,
        """
        if self.repo().sort_by_contribution():
            return author.contribution(self.path())
        return author.name()

    def total_lines(self) -> int:
        """
        Total number of lines in the markdown source file.

        Args:

        Returns:
            int
        """
        return self._total_lines
