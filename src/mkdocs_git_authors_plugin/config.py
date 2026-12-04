from mkdocs.config import config_options
from mkdocs.config.base import Config, ValidationError


class _Percentage(config_options.Type):
    def __init__(self, default: int) -> None:
        super().__init__(int, default=default)

    def run_validation(self, value: object) -> int:
        value = super().run_validation(value)
        if not 0 <= value <= 100:
            raise ValidationError(
                f"Expected a percentage between 0 and 100, got {value}"
            )
        return value


class GitAuthorsPluginConfig(Config):
    show_contribution = config_options.Type(bool, default=False)
    show_line_count = config_options.Type(bool, default=False)
    show_email_address = config_options.Type(bool, default=True)
    add_co_authors = config_options.Type(bool, default=False)
    add_page_meta = config_options.Type(bool, default=True)
    href = config_options.Type(str, default="mailto:{email}")
    count_empty_lines = config_options.Type(bool, default=True)
    fallback_to_empty = config_options.Type(bool, default=False)
    exclude = config_options.Type(list, default=[])
    ignore_commits = config_options.Type(str, default="")
    authors_file = config_options.Type(str, default="")
    ignore_authors = config_options.Type(list, default=[])
    copy_detection = config_options.Choice((0, 1, 2, 3), default=0)
    enabled = config_options.Type(bool, default=True)
    enabled_on_serve = config_options.Type(bool, default=True)
    sort_authors_by = config_options.Choice(("name", "contribution"), default="name")
    authorship_threshold_percent = _Percentage(default=0)
    strict = config_options.Type(bool, default=True)
    enable_parallel_processing = config_options.Type(bool, default=True)
