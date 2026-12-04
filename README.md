[![Actions Status](https://github.com/timvink/mkdocs-git-authors-plugin/workflows/pytest/badge.svg)](https://github.com/timvink/mkdocs-git-authors-plugin/actions)
![PyPI - Python Version](https://img.shields.io/pypi/pyversions/mkdocs-git-authors-plugin)
![PyPI](https://img.shields.io/pypi/v/mkdocs-git-authors-plugin)
![PyPI - Downloads](https://img.shields.io/pypi/dm/mkdocs-git-authors-plugin)
[![codecov](https://codecov.io/gh/timvink/mkdocs-git-authors-plugin/branch/master/graph/badge.svg)](https://codecov.io/gh/timvink/mkdocs-git-authors-plugin)

# mkdocs-git-authors-plugin

An [MkDocs](https://www.mkdocs.org/) plugin that shows the git authors of each page:

> Authors: Jane Doe, John Doe

It uses `git blame`, so it only counts authors of the lines that are on the page now.

## Setup

```bash
pip install mkdocs-git-authors-plugin
```

Add the plugin to `mkdocs.yml`:

```yaml
plugins:
  - search
  - git-authors
```

[Material for MkDocs](https://squidfunk.github.io/mkdocs-material/) 9.5.0 and newer shows the authors without further setup. With other themes, add `{{ git_page_authors }}` to a page or template.

## Documentation

See [timvink.github.io/mkdocs-git-authors-plugin](https://timvink.github.io/mkdocs-git-authors-plugin/) for options, usage and contributing guidelines.
