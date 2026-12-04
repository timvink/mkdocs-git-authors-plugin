"""
Warn when a CI runner's shallow clone may hide authors.

Adapted from https://github.com/timvink/mkdocs-git-revision-date-localized-plugin/blob/master/mkdocs_git_revision_date_localized_plugin/ci.py
"""

import logging
import os
from pathlib import Path

from mkdocs_git_authors_plugin.git.runner import commit_count, is_shallow

# Not the "mkdocs" logger, so these warnings do not fail strict builds
logger = logging.getLogger(__name__)

# (environment variable, warn if the clone has fewer commits than this, message)
_PROVIDERS = [
    (
        "GITLAB_CI",
        50,
        """
                [git-authors] Running on a GitLab runner might lead to wrong
                git authors due to a shallow git fetch depth.

                Make sure to set GIT_DEPTH to 1000 in your .gitlab-ci.yml file
                (see https://docs.gitlab.com/ee/user/project/pipelines/settings.html#git-shallow-clone).
                """,
    ),
    (
        "GITHUB_ACTIONS",
        2,
        """
                [git-authors] Running on GitHub Actions might lead to wrong
                git authors due to a shallow git fetch depth.

                Try setting fetch-depth to 0 in your GitHub Action
                (see https://github.com/actions/checkout).
                """,
    ),
    (
        "BITBUCKET_BUILD_NUMBER",
        50,
        """
                [git-authors] Running on bitbucket pipelines might lead to wrong
                git authors due to a shallow git fetch depth.

                Try setting "clone: depth" to "full" in your pipeline
                (see https://support.atlassian.com/bitbucket-cloud/docs/configure-bitbucket-pipelinesyml/
                and search 'depth').
                """,
    ),
    (
        "TF_BUILD",
        None,
        """
                [git-authors] Running on Azure pipelines with limited
                fetch-depth might lead to wrong git authors due to a shallow git fetch depth.

                Remove any Shallow Fetch settings
                (see https://docs.microsoft.com/en-us/azure/devops/pipelines/repos/pipeline-options-for-git?view=azure-devops#shallow-fetch).
                """,
    ),
]


def raise_ci_warnings(root: Path) -> None:
    """Warn when the repository at root is a shallow clone on a known CI provider."""
    if not is_shallow(root):
        return
    n_commits = commit_count(root)
    for env_var, min_commits, message in _PROVIDERS:
        if os.getenv(env_var) is not None and (
            min_commits is None or n_commits < min_commits
        ):
            logger.warning(message)
