"""Read the authors_file, which sets how authors are shown."""

from pathlib import Path

import yaml
from mkdocs.exceptions import PluginError

FIELDS = ("name", "url", "avatar")


def load_authors_file(path: Path) -> dict[str, dict[str, str]]:
    """The name, url and avatar to show for each (lowercased) email address."""

    def error(message: str) -> PluginError:
        return PluginError(f"[git-authors-plugin] The authors_file '{path}' {message}")

    if not path.is_file():
        raise error("does not exist.")
    try:
        data = yaml.safe_load(path.read_bytes())
    except yaml.YAMLError as e:
        raise error(f"is not valid YAML: {e}") from e
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise error("must map email addresses to authors.")

    authors: dict[str, dict[str, str]] = {}
    for email, author in data.items():
        if not isinstance(email, str):
            raise error(f"has a key {email!r} that is not an email address.")
        if not isinstance(author, dict):
            raise error(f"must map '{email}' to {', '.join(FIELDS)} or some of them.")
        if unknown := sorted(set(author) - set(FIELDS), key=str):
            raise error(
                f"has unknown keys for '{email}': {', '.join(map(str, unknown))}."
                f" Expected {', '.join(FIELDS)}."
            )
        for key, value in author.items():
            if not (isinstance(value, str) and value):
                raise error(f"must have a non-empty string as '{key}' of '{email}'.")
        if email.lower() in authors:
            raise error(f"has '{email}' more than once (emails ignore case).")
        authors[email.lower()] = author
    return authors
