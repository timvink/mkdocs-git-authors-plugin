"""
Note that pytest offers a `tmp_path`.
You can reproduce locally with

```python
%load_ext autoreload
%autoreload 2
import os
import tempfile
import shutil
from pathlib import Path
tmp_path = Path(tempfile.gettempdir()) / 'pytest-retrieve-authors'
if os.path.exists(tmp_path):
    shutil.rmtree(tmp_path)
os.mkdir(tmp_path)
```
"""

import logging
import os
import shutil
from typing import Any

# GitPython
import git as gitpython

from mkdocs_git_authors_plugin import util
from mkdocs_git_authors_plugin.git import repo

DEFAULT_CONFIG = {
    "show_contribution": False,
    "show_line_count": False,
    "show_email_address": True,
    "href": "mailto:{email}",
    "count_empty_lines": True,
    "fallback_to_empty": False,
    "exclude": [],
    "ignore_commits": "",
    "ignore_authors": [],
    "copy_detection": 0,
    "enabled": True,
    "enabled_on_serve": True,
    "sort_authors_by": "name",
    "authorship_threshold_percent": 0,
    "strict": True,
    # "sort_authors_by_name": True,
    # "sort_reverse": False,
}

#### Helpers ####


def setup_clean_mkdocs_folder(mkdocs_yml_path, output_path) -> Any:
    """
    Sets up a clean mkdocs directory

    outputpath/testproject
    ├── docs/
    └── mkdocs.yml

    Args:
        mkdocs_yml_path (Path): Path of mkdocs.yml file to use
        output_path (Path): Path of folder in which to create mkdocs project

    Returns:
        testproject_path (Path): Path to test project
    """

    testproject_path = output_path / "testproject"

    # Create empty 'testproject' folder
    if os.path.exists(testproject_path):
        logging.warning(
            """This command does not work on windows. 
        Refactor your test to use setup_clean_mkdocs_folder() only once"""
        )
        shutil.rmtree(testproject_path)

    # Copy correct mkdocs.yml file and our test 'docs/'
    shutil.copytree("tests/basic_setup/docs", testproject_path / "docs")
    shutil.copyfile(mkdocs_yml_path, testproject_path / "mkdocs.yml")

    return testproject_path


def setup_commit_history(testproject_path):
    """
    Initializes and creates a git commit history
    in a new mkdocs testproject.

    We commit the pages one by one in order
    to create some git depth.

    Args:
        testproject_path (Path): Path to test project

    Returns:
        repo (repo): git.Repo object
    """
    assert not os.path.exists(testproject_path / ".git")

    repo = gitpython.Repo.init(testproject_path, bare=False)
    author = "Test Person <testtest@gmail.com>"

    # Change the working directory
    cwd = os.getcwd()
    os.chdir(str(testproject_path))

    try:
        repo.git.add("mkdocs.yml")
        repo.git.commit(message="add mkdocs", author=author)

        repo.git.add("docs/first_page.md")
        repo.git.commit(message="first page", author=author)
        file_name = testproject_path / "docs/first_page.md"
        with open(file_name, "w+") as the_file:
            the_file.write("Hello\n")
        repo.git.add("docs/first_page.md")
        repo.git.commit(message="first page update 1", author=author)
        with open(file_name, "w") as the_file:
            the_file.write("# First Test Page Edited\n\nSome Lorem text")
        repo.git.add("docs/first_page.md")
        repo.git.commit(message="first page update 2", author=author)

        repo.git.add("docs/second_page.md")
        repo.git.commit(message="second page", author=author)
        repo.git.add("docs/index.md")
        repo.git.commit(message="homepage", author=author)
        repo.git.add("docs/page_with_tag.md")
        repo.git.commit(message="homepage", author=author)
        repo.git.add("docs/page_with_co_authors.md")
        repo.git.commit(
            message="co-authors commit\nCo-authored-by: Test Person <testtest@gmail.com>\nCo-authored-by: Roger Doe <rdoe@john.com>",
            author=author,
        )
        os.chdir(str(cwd))
    except:
        os.chdir(str(cwd))
        raise

    os.chdir(cwd)
    return repo


def commit_lines(r, file_name, author_name, author_email, num_of_lines=1):
    with open(file_name, "a") as the_file:
        for i in range(num_of_lines):
            the_file.write("Hello\n")

    r.index.add([file_name])
    author = gitpython.Actor(author_name, author_email)
    r.index.commit("some commit", author=author)


#### Tests ####


def test_empty_file(tmp_path) -> None:
    # Change working directory
    cwd = os.getcwd()
    os.chdir(str(tmp_path))

    # Create empty file
    file_name = str(tmp_path / "new-file")
    open(file_name, "a").close()

    # Get authors of empty, uncommitted file
    r = gitpython.Repo.init(tmp_path)

    repo_instance = repo.Repo()
    repo_instance.set_config(DEFAULT_CONFIG)
    # TODO: should throw an error?
    repo_instance.page(file_name)

    authors = repo_instance.get_authors()
    assert authors == []

    # Get authors of empty but committed file
    r.index.add([file_name])
    author = gitpython.Actor("Tim", "abc@abc.com")
    r.index.commit("initial commit", author=author)

    repo_instance.page(file_name)
    authors = repo_instance.get_authors()
    assert authors == []

    os.chdir(cwd)


def test_retrieve_authors_empty_lines(tmp_path):
    """
    Empty and whitespace-only lines (also with CRLF line endings) only count
    towards an author when count_empty_lines is enabled.
    """
    cwd = os.getcwd()
    os.chdir(str(tmp_path))
    try:
        r = gitpython.Repo.init(tmp_path)
        page = tmp_path / "page.md"

        def commit(content, name):
            with open(page, "ab") as f:
                f.write(content)
            r.index.add([str(page)])
            r.index.commit(
                "commit", author=gitpython.Actor(name, f"{name.lower()}@abc.com")
            )

        commit(b"Alice line\n\nAlice line\n", "Alice")
        commit(b"\n\n", "Bob")  # only empty lines
        commit(b"   \n\t\n", "Carol")  # only whitespace
        commit(b"\r\n", "Erin")  # empty line with CRLF ending
        # The commit's first line on the page is empty, the second is not
        commit(b"\nDave line\n", "Dave")

        def lines(count_empty_lines):
            repo_instance = repo.Repo()
            repo_instance.set_config(
                {**DEFAULT_CONFIG, "count_empty_lines": count_empty_lines}
            )
            p = repo_instance.page(str(page))
            return p.total_lines(), {
                a.name(): a.lines(p.path()) for a in p.get_authors()
            }

        assert lines(False) == (3, {"Alice": 2, "Dave": 1})
        assert lines(True) == (
            10,
            {"Alice": 3, "Bob": 2, "Carol": 2, "Erin": 1, "Dave": 2},
        )
    finally:
        os.chdir(cwd)


def test_new_file_not_committed_yet(tmp_path) -> None:
    """New, uncommitted pages are attributed to 'Not Committed Yet' (#41)."""
    cwd = os.getcwd()
    os.chdir(str(tmp_path))
    r = gitpython.Repo.init(tmp_path)
    (tmp_path / ".gitignore").write_text("ignored.md\n")

    # Staged file in a repository without commits
    staged = tmp_path / "staged.md"
    staged.write_text("Hello\nWorld\n")
    r.index.add([str(staged)])

    repo_instance = repo.Repo()
    repo_instance.set_config(DEFAULT_CONFIG)
    authors = repo_instance.page(staged).get_authors()
    assert [(a.name(), a.email(), a.lines(staged)) for a in authors] == [
        ("Not Committed Yet", "not.committed.yet", 2)
    ]

    r.index.commit("initial commit", author=gitpython.Actor("Tim", "abc@abc.com"))

    # Untracked file in a repository with commits
    untracked = tmp_path / "untracked.md"
    untracked.write_text("Hello\n")
    authors = repo_instance.page(untracked).get_authors()
    assert [(a.name(), a.lines(untracked)) for a in authors] == [
        ("Not Committed Yet", 1)
    ]

    # Ignored files will never be committed, so get no authors
    ignored = tmp_path / "ignored.md"
    ignored.write_text("Hello\n")
    assert repo_instance.page(ignored).get_authors() == []

    # A committed file whose git blame fails is not new
    committed = tmp_path / "committed.md"
    committed.write_text("Hello\n")
    r.index.add([str(committed)])
    r.index.commit("add committed.md", author=gitpython.Actor("Tim", "abc@abc.com"))
    repo_instance = repo.Repo()
    repo_instance.set_config({**DEFAULT_CONFIG, "ignore_commits": "missing-file"})
    assert repo_instance.page(committed).get_authors() == []

    # Uncommitted lines have no commit message to read co-authors from
    repo_instance = repo.Repo()
    repo_instance.set_config({**DEFAULT_CONFIG, "add_co_authors": True})
    authors = repo_instance.page(untracked).get_authors()
    assert [a.name() for a in authors] == ["Not Committed Yet"]

    os.chdir(cwd)


def test_retrieve_authors(tmp_path):
    """
    Builds a fake git project with some commits.

    Args:
        tmp_path (PosixPath): Directory of a tempdir
    """
    cwd = os.getcwd()
    os.chdir(str(tmp_path))

    # Create file
    file_name = str(tmp_path / "new-file")
    with open(file_name, "w") as the_file:
        the_file.write("Hello\n")

    # Create git repo and commit file
    r = gitpython.Repo.init(tmp_path)
    r.index.add([file_name])
    author = gitpython.Actor("Tim", "abc@abc.com")
    r.index.commit("initial commit", author=author)

    # Test retrieving author
    repo_instance = repo.Repo()
    repo_instance.set_config(DEFAULT_CONFIG)
    repo_instance.page(file_name)

    authors = repo_instance.get_authors()
    assert len(authors) == 1
    # We don't want to test datetime
    authors = util.page_authors(authors, file_name)
    authors[0]["last_datetime"] = None

    assert authors == [
        {
            "name": "Tim",
            "email": "abc@abc.com",
            "last_datetime": None,
            "lines": 1,
            "lines_all_pages": 1,
            "contribution": "100.0%",
            "contribution_all_pages": "100.0%",
        }
    ]

    # Now add a line to the file
    # From a second author with same email
    with open(file_name, "a+") as the_file:
        the_file.write("World\n")
    r.index.add([file_name])
    author = gitpython.Actor("Tim2", "abc@abc.com")
    r.index.commit("another commit", author=author)

    repo_instance = repo.Repo()
    repo_instance.set_config(DEFAULT_CONFIG)
    repo_instance.page(file_name)
    authors = repo_instance.get_authors()
    authors = util.page_authors(authors, file_name)
    authors[0]["last_datetime"] = None

    assert authors == [
        {
            "name": "Tim",
            "email": "abc@abc.com",
            "last_datetime": None,
            "lines": 2,
            "lines_all_pages": 2,
            "contribution": "100.0%",
            "contribution_all_pages": "100.0%",
        }
    ]

    # Then a third commit from a new author
    with open(file_name, "a+") as the_file:
        the_file.write("A new line\n")
    r.index.add([file_name])
    author = gitpython.Actor("John", "john@abc.com")
    r.index.commit("third commit", author=author)

    repo_instance = repo.Repo()
    repo_instance.set_config(DEFAULT_CONFIG)
    repo_instance.page(file_name)
    authors = repo_instance.get_authors()
    authors = util.page_authors(authors, file_name)
    authors[0]["last_datetime"] = None
    authors[1]["last_datetime"] = None

    assert authors == [
        {
            "name": "John",
            "email": "john@abc.com",
            "last_datetime": None,
            "lines": 1,
            "lines_all_pages": 1,
            "contribution": "33.33%",
            "contribution_all_pages": "33.33%",
        },
        {
            "name": "Tim",
            "email": "abc@abc.com",
            "last_datetime": None,
            "lines": 2,
            "lines_all_pages": 2,
            "contribution": "66.67%",
            "contribution_all_pages": "66.67%",
        },
    ]
    os.chdir(cwd)


def test_retrieve_authors_ignoring_commits(tmp_path):
    """
    Builds a fake git project with some commits.

    Args:
        tmp_path (PosixPath): Directory of a tempdir
    """
    cwd = os.getcwd()
    os.chdir(str(tmp_path))

    # Create file
    file_name = str(tmp_path / "new-file")
    with open(file_name, "w") as the_file:
        the_file.write("line 1\n")
        the_file.write("line 2\n")

    # Create git repo and commit file
    r = gitpython.Repo.init(tmp_path)
    r.index.add([file_name])
    author = gitpython.Actor("Tim", "abc@abc.com")
    r.index.commit("initial commit", author=author)

    # Update the file
    with open(file_name, "w") as the_file:
        the_file.write("line 1.1\n")
        the_file.write("line 2.1\n")
    r.index.add([file_name])
    author = gitpython.Actor("John", "john@abc.com")
    commit = r.index.commit("second commit", author=author)

    repo_instance = repo.Repo()
    repo_instance.set_config(DEFAULT_CONFIG)
    repo_instance.page(file_name)
    authors = repo_instance.get_authors()
    authors = util.page_authors(authors, file_name)
    authors[0]["last_datetime"] = None

    assert authors == [
        {
            "name": "John",
            "email": "john@abc.com",
            "last_datetime": None,
            "lines": 2,
            "lines_all_pages": 2,
            "contribution": "100.0%",
            "contribution_all_pages": "100.0%",
        }
    ]

    # Get the authors while ignoring the last commit
    ignored_commits_files = str(tmp_path / "ignored_commits.txt")
    with open(ignored_commits_files, "w") as the_file:
        the_file.write(commit.hexsha + "\n")
    repo_instance = repo.Repo()
    config = DEFAULT_CONFIG.copy()
    config["ignore_commits"] = ignored_commits_files
    repo_instance.set_config(config)
    repo_instance.page(file_name)
    authors = repo_instance.get_authors()
    authors = util.page_authors(authors, file_name)
    authors[0]["last_datetime"] = None

    assert authors == [
        {
            "name": "Tim",
            "email": "abc@abc.com",
            "last_datetime": None,
            "lines": 2,
            "lines_all_pages": 2,
            "contribution": "100.0%",
            "contribution_all_pages": "100.0%",
        },
    ]

    os.chdir(cwd)


def test_retrieve_authors_ignoring_emails(tmp_path):
    """
    Builds a fake git project with some commits.

    Args:
        tmp_path (PosixPath): Directory of a tempdir
    """
    cwd = os.getcwd()
    os.chdir(str(tmp_path))

    # Create file
    file_name = str(tmp_path / "new-file")
    with open(file_name, "w") as the_file:
        the_file.write("line 1\n")
        the_file.write("line 2\n")

    # Create git repo and commit file
    r = gitpython.Repo.init(tmp_path)
    r.index.add([file_name])
    author = gitpython.Actor("Tim", "abc@abc.com")
    r.index.commit("initial commit", author=author)

    # Add more content
    with open(file_name, "a+") as the_file:
        the_file.write("line 3\n")
        the_file.write("line 4\n")
    r.index.add([file_name])
    author = gitpython.Actor("John", "john@abc.com")
    r.index.commit("second commit", author=author)

    # Get the authors while ignoring john@abc.com user
    repo_instance = repo.Repo()
    config = DEFAULT_CONFIG.copy()
    config["ignore_authors"] = ["john@abc.com"]
    repo_instance.set_config(config)
    repo_instance.page(file_name)
    authors = repo_instance.get_authors()
    authors = util.page_authors(authors, file_name)
    authors[0]["last_datetime"] = None
    authors[1]["last_datetime"] = None

    assert authors == [
        {
            "contribution": "0.0%",
            "contribution_all_pages": "0.0%",
            "email": "john@abc.com",
            "last_datetime": None,
            "lines": 0,
            "lines_all_pages": 0,
            "name": "John",
        },
        {
            "name": "Tim",
            "email": "abc@abc.com",
            "last_datetime": None,
            "lines": 2,
            "lines_all_pages": 2,
            "contribution": "100.0%",
            "contribution_all_pages": "100.0%",
        },
    ]

    os.chdir(cwd)


def test_mkdocs_in_git_subdir(tmp_path):
    """
    Sometimes `mkdocs.yml` is not in the root of the repo.
    We need to make sure things still work in this edge case.

    tmp_path/testproject
    website/
        ├── docs/
        └── mkdocs.yml
    """
    testproject_path = tmp_path / "testproject"

    shutil.copytree(
        "tests/basic_setup/docs", str(testproject_path / "website" / "docs")
    )
    shutil.copyfile(
        "tests/basic_setup/mkdocs.yml", str(testproject_path / "website" / "mkdocs.yml")
    )

    cwd = os.getcwd()
    os.chdir(str(testproject_path))

    # Create file
    file_name = str(testproject_path / "website" / "new-file")
    with open(file_name, "w") as the_file:
        the_file.write("Hello\n")

    # Create git repo and commit file
    r = gitpython.Repo.init(testproject_path)
    r.index.add([file_name])
    author = gitpython.Actor("Tim", "abc@abc.com")
    r.index.commit("initial commit", author=author)

    # Test retrieving author
    repo_instance = repo.Repo()
    repo_instance.set_config(DEFAULT_CONFIG)
    repo_instance.page(file_name)

    authors = repo_instance.get_authors()
    assert len(authors) == 1
    # We don't want to test datetime
    authors = util.page_authors(authors, file_name)
    authors[0]["last_datetime"] = None

    assert authors == [
        {
            "name": "Tim",
            "email": "abc@abc.com",
            "last_datetime": None,
            "lines": 1,
            "lines_all_pages": 1,
            "contribution": "100.0%",
            "contribution_all_pages": "100.0%",
        }
    ]

    os.chdir(cwd)


def test_page_authors_summary(tmp_path):
    """
    Builds a fake git project with some commits.

    Args:
        tmp_path (PosixPath): Directory of a tempdir
    """
    cwd = os.getcwd()
    os.chdir(str(tmp_path))

    config = DEFAULT_CONFIG.copy()

    # Create a git repo and file
    r = gitpython.Repo.init(tmp_path)
    file_name = str(tmp_path / "new-file")

    # Initial commit
    commit_lines(r, file_name, "Tim", "abc@abc.com")

    repo_instance = repo.Repo()
    repo_instance.set_config(config)
    page_instance = repo_instance.page(file_name)

    authors_summary = util.page_authors_summary(page_instance, config)

    assert (
        authors_summary == "<span class='git-page-authors git-authors'>"
        "<a href='mailto:abc@abc.com'>Tim</a>"
        "</span>"
    )

    # Now add a line to the file
    # From a second author with same email
    commit_lines(r, file_name, "Tim2", "abc@abc.com")

    repo_instance = repo.Repo()
    repo_instance.set_config(config)
    page_instance = repo_instance.page(file_name)

    authors_summary = util.page_authors_summary(page_instance, config)

    assert (
        authors_summary == "<span class='git-page-authors git-authors'>"
        "<a href='mailto:abc@abc.com'>Tim</a>"
        "</span>"
    )

    # Then a third commit from a new author
    commit_lines(r, file_name, "John", "john@abc.com")

    repo_instance = repo.Repo()
    repo_instance.set_config(config)
    page_instance = repo_instance.page(file_name)

    authors_summary = util.page_authors_summary(page_instance, config)

    assert (
        authors_summary == "<span class='git-page-authors git-authors'>"
        "<a href='mailto:john@abc.com'>John</a>, "
        "<a href='mailto:abc@abc.com'>Tim</a>"
        "</span>"
    )

    os.chdir(cwd)


def test_page_authors_summary_showing_contribution(tmp_path):
    """
    Builds a fake git project with some commits.

    Args:
        tmp_path (PosixPath): Directory of a tempdir
    """
    cwd = os.getcwd()
    os.chdir(str(tmp_path))

    config = DEFAULT_CONFIG.copy()
    config["show_contribution"] = True

    # Create a git repo and file
    r = gitpython.Repo.init(tmp_path)
    file_name = str(tmp_path / "new-file")

    # Initial commit
    commit_lines(r, file_name, "Tim", "abc@abc.com")

    repo_instance = repo.Repo()
    repo_instance.set_config(config)
    page_instance = repo_instance.page(file_name)

    authors_summary = util.page_authors_summary(page_instance, config)

    # Contribution is not shown if there is only single Author
    assert (
        authors_summary == "<span class='git-page-authors git-authors'>"
        "<a href='mailto:abc@abc.com'>Tim</a>"
        "</span>"
    )

    # Now add a line to the file
    # From a second author with same email
    commit_lines(r, file_name, "Tim2", "abc@abc.com")

    repo_instance = repo.Repo()
    repo_instance.set_config(config)
    page_instance = repo_instance.page(file_name)

    authors_summary = util.page_authors_summary(page_instance, config)

    # Contribution is not shown if there is only single Author
    assert (
        authors_summary == "<span class='git-page-authors git-authors'>"
        "<a href='mailto:abc@abc.com'>Tim</a>"
        "</span>"
    )

    # Then a third commit from a new author
    commit_lines(r, file_name, "John", "john@abc.com")

    repo_instance = repo.Repo()
    repo_instance.set_config(config)
    page_instance = repo_instance.page(file_name)

    authors_summary = util.page_authors_summary(page_instance, config)

    # Contribution is shown if there are multiple authors, ordered by contribution
    assert (
        authors_summary == "<span class='git-page-authors git-authors'>"
        "<a href='mailto:abc@abc.com'>Tim</a> (66.67%), "
        "<a href='mailto:john@abc.com'>John</a> (33.33%)"
        "</span>"
    )

    os.chdir(cwd)


def test_page_authors_summary_showing_contribution_ordering_by_page_contribution(
    tmp_path,
):
    """
    Builds a fake git project with some commits.

    Args:
        tmp_path (PosixPath): Directory of a tempdir
    """
    cwd = os.getcwd()
    os.chdir(str(tmp_path))

    config = DEFAULT_CONFIG.copy()
    config["show_contribution"] = True

    # Create a git repo and files
    r = gitpython.Repo.init(tmp_path)
    file_name = str(tmp_path / "new-file")
    file_name2 = str(tmp_path / "new-file2")

    # Commits by multiple authors on multiple files
    commit_lines(r, file_name, "Tim", "tim@abc.com", 8)
    commit_lines(r, file_name, "John", "john@abc.com", 4)
    commit_lines(r, file_name, "Thomas", "thomas@abc.com", 2)

    commit_lines(r, file_name2, "Tim", "tim@abc.com", 4)
    commit_lines(r, file_name2, "John", "john@abc.com", 16)
    commit_lines(r, file_name2, "Thomas", "thomas@abc.com", 8)

    repo_instance = repo.Repo()
    repo_instance.set_config(config)
    page_instance = repo_instance.page(file_name)
    page_instance2 = repo_instance.page(file_name2)

    authors_summary = util.page_authors_summary(page_instance, config)

    # Contribution is shown if there are multiple authors, ordered by contribution on page
    assert (
        authors_summary == "<span class='git-page-authors git-authors'>"
        "<a href='mailto:tim@abc.com'>Tim</a> (57.14%), "
        "<a href='mailto:john@abc.com'>John</a> (28.57%), "
        "<a href='mailto:thomas@abc.com'>Thomas</a> (14.29%)"
        "</span>"
    )

    authors_summary = util.page_authors_summary(page_instance2, config)

    assert (
        authors_summary == "<span class='git-page-authors git-authors'>"
        "<a href='mailto:john@abc.com'>John</a> (57.14%), "
        "<a href='mailto:thomas@abc.com'>Thomas</a> (28.57%), "
        "<a href='mailto:tim@abc.com'>Tim</a> (14.29%)"
        "</span>"
    )

    os.chdir(cwd)


def test_summarize_authors():
    """
    Test summary functions.
    TODO
    """
    pass
    # authors = [
    #     {'name' : 'Tim',
    #      'email' : 'abc@abc.com',
    #      'contribution' : '64.23%'
    #     }
    # ]

    # # Default case: don't show contribution
    # config = { 'show_contribution' : False }
    # summary = util.Util().summarize(authors, config)
    # assert summary == "<span class='git-authors'><a href='mailto:abc@abc.com'>Tim</a></span>"

    # # Do show contribution,
    # # but hide it because there's only one author
    # config = { 'show_contribution' : True }
    # summary = util.Util().summarize(authors, config)
    # assert summary == "<span class='git-authors'><a href='mailto:abc@abc.com'>Tim</a></span>"

    # # Add another author
    # authors.append({
    #     'name' : 'Tom',
    #     'email' : 'efg@efg.org',
    #     'contribution' : '35.77%'
    # })
    # # Now contribution is displayed
    # summary = util.Util().summarize(authors, config)
    # assert summary == "<span class='git-authors'><a href='mailto:abc@abc.com'>Tim</a> (64.23%), <a href='mailto:efg@efg.org'>Tom</a> (35.77%)</span>"


def test_authorship_threshold_and_contribution_sort(tmp_path):
    """
    authorship_threshold_percent and sort_authors_by: contribution
    apply to page and site authors (issue #72).
    """
    cwd = os.getcwd()
    os.chdir(str(tmp_path))

    config = DEFAULT_CONFIG.copy()
    config["sort_authors_by"] = "contribution"
    config["authorship_threshold_percent"] = 10

    r = gitpython.Repo.init(tmp_path)
    file_name = str(tmp_path / "new-file")
    file_name2 = str(tmp_path / "new-file2")
    commit_lines(r, file_name, "Big", "big@abc.com", 95)
    commit_lines(r, file_name, "Mid", "mid@abc.com", 4)
    commit_lines(r, file_name, "Tiny", "tiny@abc.com", 1)
    commit_lines(r, file_name2, "Mid", "mid@abc.com", 60)
    commit_lines(r, file_name2, "Big", "big@abc.com", 40)

    repo_instance = repo.Repo()
    repo_instance.set_config(config)
    page = repo_instance.page(file_name)
    page2 = repo_instance.page(file_name2)

    assert [a.name() for a in page.get_authors()] == ["Big"]
    assert [a.name() for a in page2.get_authors()] == ["Mid", "Big"]
    # Site: Big 135/200, Mid 64/200, Tiny 1/200 (0.5%)
    assert [a.name() for a in repo_instance.get_authors()] == ["Big", "Mid"]

    os.chdir(cwd)



def test_retrieve_authors_copy_detection(tmp_path):
    """
    Lines copied from another file are attributed to their original authors
    when copy_detection is enabled.
    """
    cwd = os.getcwd()
    os.chdir(str(tmp_path))
    try:
        r = gitpython.Repo.init(tmp_path)

        def commit(message, name):
            author = gitpython.Actor(name, f"{name.lower()}@abc.com")
            r.index.commit(message, author=author)

        def lines(name):
            # Copy detection ignores short blocks, so use long lines
            return "".join(
                f"{name} wrote this fairly long line of documentation text number {i}\n"
                for i in range(6)
            )

        big = tmp_path / "big.md"
        big.write_text(lines("Alice"))
        r.index.add([str(big)])
        commit("init", "Alice")
        big.write_text(lines("Alice") + lines("Bob") + lines("Erin"))
        r.index.add([str(big)])
        commit("more", "Bob")

        # Split the page into three smaller pages in one commit
        content = big.read_text().splitlines(keepends=True)
        for i in range(3):
            (tmp_path / f"part{i}.md").write_text("".join(content[i * 6 : i * 6 + 6]))
        r.index.remove([str(big)], working_tree=True)
        r.index.add([str(tmp_path / f"part{i}.md") for i in range(3)])
        commit("split", "Carol")

        # Copy a page without changing the original
        (tmp_path / "copy.md").write_text((tmp_path / "part2.md").read_text())
        r.index.add([str(tmp_path / "copy.md")])
        commit("copy", "Dave")

        def authors(path, copy_detection):
            repo_instance = repo.Repo()
            repo_instance.set_config(
                {**DEFAULT_CONFIG, "copy_detection": copy_detection}
            )
            page = repo_instance.page(str(tmp_path / path))
            return [a.name() for a in page.get_authors()]

        assert authors("part1.md", 0) == ["Carol"]
        assert authors("part1.md", 1) == ["Bob"]
        assert authors("copy.md", 1) == ["Dave"]
        assert authors("copy.md", 2) == ["Bob"]
        assert authors("copy.md", 3) == ["Bob"]
    finally:
        os.chdir(cwd)
