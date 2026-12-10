# CLAUDE.md — unionai-docs-infra

The build system for the Union.ai docs site: Hugo config, layouts and shortcodes, static assets, the
Python build tools, scripts and redirect data. `unionai-docs` holds the content and pins this repo as
a submodule at `unionai-docs-infra/`.

This file covers this repo's own files. The rules for writing pages (voice and style, authoring,
variant gating in pages, security claims) live in `unionai-docs`' `CLAUDE.md` and `.claude/rules/`.
Don't copy them here: one copy, in the repo that holds the pages.

## Path-scoped rules

`.claude/rules/` carries subsystem knowledge that loads only when you touch the matching files:
search indexes, routing and redirects, the API generator, the LLM surface, and variant and version
config. `contributing.md` there loads always: **`pytest` is the required status check**, so run
the tests before handing over. **With the Docsy plugin installed, changes on GitHub go through
Docsy's tools, not `gh` or `git push`.** That file says how the local work fits around them.

## How changes ship

**Content is versioned; chrome is promoted (DOC-1329).** This repo has one line, `main`, and the
same infra serves both docs lines: `unionai-docs` `main` (v2) and `v1` each pin it by commit. A
merge here reaches production only when a `unionai-docs` branch bumps its pointer, never through a
cut. Details: `VERSIONING.md`.

## Project overview

One source builds two variants of the site:
- **flyte** — open-source Flyte
- **union** — Union.ai (BYOC and Self-managed deployments)

## Layout

- `Makefile` — the real build logic (the parent's top-level `Makefile` forwards to it)
- `Makefile.api.sdk`, `Makefile.api.plugins` — API reference generation
- `hugo.toml`, `hugo.site.toml`, `hugo.ver.toml`, `config.{variant}.toml` — Hugo config
- `layouts/` — templates, partials and shortcodes; `themes/` — the Hugo theme
- `assets/`, `static/` — JS (including the API-reference autolinkers), CSS and images
- `tools/` — Python build tools; `scripts/` — build shell scripts
- `redirects.csv` — redirect data
- `tests/` — pytest suite for the tools

## Building and testing

The site builds from a `unionai-docs` checkout: its top-level `Makefile` forwards to this repo's.
This repo alone doesn't build the site.

```bash
# In a unionai-docs checkout (requires hugo.local.toml setup first)
cp hugo.local.toml~sample hugo.local.toml  # First time only
make dev                                    # Dev server at localhost:1313
make dist                                   # Build all variants to dist/
make serve PORT=4444                        # Serve dist/ locally

# In this repo: the tool tests, as CI runs them (.github/workflows/test.yml)
uv run --with pytest --with pyyaml pytest tests/ -ra
```

## Hugo configuration chain

Configs merge in order (`scripts/run_hugo.sh` for builds, the `Makefile`'s `hugo server` for dev):
1. `hugo.toml` — Core settings (directory remapping for layouts, etc.)
2. `hugo.site.toml` — Site-wide settings, including the variant keys
3. `hugo.ver.toml` — Version definitions
4. `config.{variant}.toml` in builds; `hugo.dev.toml` in dev
5. In dev, the parent's `hugo.local.toml` — local overrides (not committed)

`hugo.local.toml` keys: `variant`, `show_inactive`, `highlight_active`, `highlight_keys`.

## Shortcodes and page settings

The shortcodes pages use are implemented in `layouts/shortcodes/`: `variant`, `key`, `docs_home`,
`tabs`/`tab`, `code` (with `# {{docs-fragment name}}` fragments), `link-card`, `py_class_ref` and
others. Examples render at `http://localhost:1313/__docs_builder__/shortcodes/` (dev mode only).
**Inside container shortcodes, Markdown content needs a `{{< markdown >}}` wrapper.**

The layouts read these front-matter keys: `title`, `weight` (lower is higher in the nav; `0` or
missing sorts alphabetically at the end), `variants`, `top_menu`, `sidebar_expanded`, `toc_max`,
`mermaid`.

Variant keys for `{{< key ... >}}` are defined in `hugo.site.toml` under `[params.key]`.

## Build constraints

- Pre-build checks block absolute URLs to union.ai/docs — pages use `{{< docs_home {variant} >}}`
  instead
- Hugo version must be >= the pin in `.hugoversion` (currently 0.161.1). **The floor equals the
  pin** so local dev and CI build with the same Hugo; `scripts/pre-flight.sh` fails below it and warns
  above it (brew tracks latest, so running ahead of CI is the common skew and the one a floor
  cannot catch)
- Python >= 3.10 required for the build tools (`requires-python` in `pyproject.toml`); CI runs 3.12

## API documentation

Generated from Python docstrings by `tools/api_generator` (respects `__all__`; ignores `_`-prefixed
items and imports) into `unionai-docs`' `content/api-reference/`. See
`.claude/rules/generated-content.md` and `tools/api_generator/README.md`.

`assets/js/inline-code-linker.js` and `codeblock-linker.js` link inline code and Python code blocks
to the API reference at runtime, resolving against the parent's `linkmap/*-linkmap.json`. How to
write for them is in `unionai-docs`' `.claude/rules/authoring.md`.

## Redirects

Managed in `redirects.csv`, deployed automatically by `unionai-docs`' `deploy-redirects.yml` workflow. The CSV cannot express
patterns and retired pins need no row. See `.claude/rules/routing-redirects.md` and
`ROUTING-ARCHITECTURE.md`.

## LLM documentation pipeline

Every page gets a clean Markdown twin at **`<path>.md`**, plus `llms.txt` and `llms-full.txt` per
variant. **One shape only** — `page.md`, `section.md` and `_section.md` are retired and no longer
generated. See `.claude/rules/llm-surface.md` and `README.md`.
