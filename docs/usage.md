# Usage

## In supported themes

- [mkdocs-material](https://github.com/squidfunk/mkdocs-material):  offers deep integration for this plugin. No additional setup is required, and styling is taken care of also (see [docs](https://squidfunk.github.io/mkdocs-material/setup/adding-a-git-repository/?h=authors#document-authors). Sponsoring Mkdocs Material is great way to give support MkDocs and really helps the MkDocs open source ecosystem.

## In markdown pages

You can use the following jinja tags to insert content into your markdown pages:

- <code>\{\{&nbsp;git_page_authors \}\}</code> a summary of the authors of a page. Output wrapped in `<span class='git-page-authors'>`
- <code>\{\{&nbsp;git_site_authors \}\}</code> a summary of all authors of all pages in your site. Output wrapped in `<span class='git-site-authors'>`

For example, adding <code>\{\{ git_page_authors \}\}</code> could insert:

```html
<span class='git-page-authors'><a href='mailto:jane@abc.com'>Jane Doe</a><a href='mailto:john@abc.com'>John Doe</a></span>
```

Which renders as:

> [Jane Doe](mailto:jane@abc.com), [John Doe](mailto:john@abc.com)

Lines that are not committed yet, including all lines of a new page that git does not track yet, are attributed to the author `Not Committed Yet`. Files ignored by git are not attributed.


## In theme customizations

[MkDocs](https://www.mkdocs.org/) offers possibilities to [customize an existing theme](https://www.mkdocs.org/user-guide/styling-your-docs/#customizing-a-theme). See two examples below:

### mkdocs-material theme

The [mkdocs-material](https://github.com/squidfunk/mkdocs-material) theme has [built-in integration](https://squidfunk.github.io/mkdocs-material/setup/adding-a-git-repository/#document-authors) for git-authors starting from version 9.5.0.

Material renders the page authors with its own template, which shows only names (and `mailto:` links when `show_email_address` is enabled). It ignores [`show_contribution`](options.md#show_contribution) and [`href`](options.md#href). To use this plugin's rendering instead, [override](https://squidfunk.github.io/mkdocs-material/customization/#overriding-partials) the `partials/source-file.html` partial:

1) Copy `material/templates/partials/source-file.html` from your installed mkdocs-material version to `docs/overrides/partials/source-file.html`.
2) In the `render_authors` macro, replace the contents of the `<nav>` element (the `{% for author in authors %}` loop) with `{{ git_page_authors }}`.
3) Set `custom_dir: docs/overrides` under `theme` in `mkdocs.yml`.

If you use mkdocs-material theme version lower than 9.5.0 you can implement git-authors by [overriding a template block](https://squidfunk.github.io/mkdocs-material/customization/#overriding-blocks):

1) Create a new file `main.html` in `docs/overrides`:

```html
{% extends "base.html" %}

{% block content %}
  {{ super() }}

  {% if git_page_authors %}
    <div class="md-source-date">
      <small>
          Authors: {{ git_page_authors | default('enable mkdocs-git-authors-plugin') }}
      </small>
    </div>
  {% endif %}
{% endblock %}
```

2) In `mkdocs.yml` make sure to specify the custom directory with the theme overrides:

```yaml
theme:
    name: material
    custom_dir: docs/overrides
```

### mkdocs theme

In the default MkDocs theme we can use overriding partials to add the git-authors info below the page content.

1) Create a new file `content.html` in `docs/overrides`:

```html
<!-- Overwrites content.html base mkdocs theme, taken from 
https://github.com/mkdocs/mkdocs/blob/master/mkdocs/themes/mkdocs/content.html -->

{% if page.meta.source %}
    <div class="source-links">
    {% for filename in page.meta.source %}
        <span class="label label-primary">{{ filename }}</span>
    {% endfor %}
    </div>
{% endif %}

{{ page.content }}

{% if git_page_authors %}
  <p><small>Authors: {{ git_page_authors | default('enable mkdocs-git-authors-plugin') }}</small></p>
{% endif %}
```

2) In `mkdocs.yml` make sure to specify the custom directory with the theme overrides:

```yaml
theme:
    name: mkdocs
    custom_dir: docs/overrides
```

## In theme templates

To add more detailed git author information to your theme you can [customize a MkDocs theme](https://www.mkdocs.org/user-guide/styling-your-docs/#customizing-a-theme) or even [develop your own](https://www.mkdocs.org/user-guide/custom-themes/). 

When enabling this plugin, you will have access to the jinja2 variable `git_info` which contains as dict with the following structure:

```python
{
  'page_authors' : [
    {
    'name' : 'Jane Doe',
    'email' : 'jane@abc.com',
    'last_datetime' : datetime.datetime(),
    'lines' : 200,
    'contribution' : '40.0%'
  },
  {
    'name' : 'John Doe',
    'email' : 'john@abc.com',
    'last_datetime' : datetime.datetime(),
    'lines' : 300,
    'contribution' : '60.0%'
  }
 ],
 'site_authors' : # same structure
}
```

#### Example usage in theme development

An example of how to use in your templates:

```html
{% if git_info %}
  {%- for author in git_info.get('page_authors') -%}
    <a href="{{ author.email }}" title="{{ author.name }}">
      {{ author.name }}
    </a>,
  {%- endfor -%}
{% endif %}
```

Alternatively, you could use the simple pre-formatted `{{ git_page_authors }}` to insert a summary of the authors.

## Generated pages

Pages generated by another plugin have no git history of their own. If the generating plugin points the page's edit link at a source file, the page gets the authors of that file instead.

With [mkdocs-gen-files](https://github.com/oprypin/mkdocs-gen-files), for example in the [mkdocstrings API docs recipe](https://mkdocstrings.github.io/recipes/), call `set_edit_path`:

```python
mkdocs_gen_files.set_edit_path("reference/mod.md", "../src/pkg/mod.py")
```

The edit path can be relative to the `docs_dir` or to the repository root. Authors are counted for the whole source file, not only for the lines that end up on the page. Generated pages without such a source file get no page authors.
