# Contributing

Contributions are welcome. Some guidelines:

- For larger changes, open an issue first to discuss the design. The maintainers have the final word.
- Keep the plugin simple for users. Add options only when they help most users.
- Expect a response within 7 days. If you have not heard anything by then, ping the thread.
- Issues and pull requests that will not be resolved or merged are closed early.

## Development {#unit-tests}

We use [uv](https://docs.astral.sh/uv/). Run the tests:

```bash
uv run pytest
```

Add tests for your changes where it makes sense.

Serve one of the test sites to try your changes:

```bash
uv run mkdocs serve -f tests/basic_setup/mkdocs_complete_material.yml
```

Follow the style of the existing code. Use Google-style docstrings.

## Documentation {#documentation-site}

Preview the documentation with `uv run mkdocs serve`. GitHub Actions builds it with `mkdocs build --strict` on each pull request, and publishes it to GitHub Pages on each push to `master`.
