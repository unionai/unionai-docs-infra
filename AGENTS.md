# AGENTS.md — unionai-docs-infra

For coding agents other than Claude Code: Codex, Cursor, Copilot, Gemini CLI and others. Claude Code
reads `CLAUDE.md` and `.claude/rules/` instead. This file points you at the same files and tells you
what Claude Code gets from them automatically. It covers this repo; the rules for writing pages are
in `unionai-docs`.

## Read first

- `CLAUDE.md`: what this repo is, how infra changes ship to production, the build and the tests.
- `.claude/rules/contributing.md`: the rules for every change, including the required `pytest`
  check, the one `main` line and how a merge reaches production through `unionai-docs`' pointer.

## With Docsy, changes on GitHub go through Docsy

If Docsy's MCP server is connected (a server named `docsy`, whose tools include `open_pr`, `merge_pr`
and `whoami`), every change on GitHub to `unionai-docs`, `unionai-docs-infra` or `unionai-examples`
goes through its tools, never `gh` or `git push`. That covers opening, pushing to, commenting on and
merging pull requests, and dispatching a cut. Reading is fine (`git fetch`, `gh pr view`). Do the
work itself locally: read from `origin/main`, edit in a worktree, run the tests, then hand Docsy the
finished files. `contributing.md` has the details and the one exception (`redirects.csv`).

Without Docsy, use git and `gh` as usual, following `contributing.md`.

## Before you edit, read the rule for what you're touching

Claude Code loads these by path. Read them yourself before you edit a matching file.

| When you edit | Read, in `.claude/rules/` |
| --- | --- |
| `tools/api_generator/`, `tools/api_*.py`, `Makefile.api.sdk`, `Makefile.api.plugins` | `generated-content.md` |
| `redirects.csv`, `ROUTING-ARCHITECTURE.md`, `scripts/build_versions.sh` | `routing-redirects.md` |
| `tools/algolia_indexer/`, `layouts/partials/search.html`, `SITEMAPS-AND-SEARCH.md` | `search-indexes.md` |
| `tools/llms_generator/`, `layouts/_default/single.md` or `list.md` | `llm-surface.md` |
| `config.union.toml`, `config.flyte.toml`, `hugo.ver.toml`, `layouts/shortcodes/variant.html` | `variants-and-versions.md` |

Two rules worth knowing before you start:

- **Never hand-edit `unionai-docs`' `content/api-reference/`.** It is generated from docstrings by
  the generator here; see `generated-content.md`.
- **Read from `origin`, not the working tree.** These repos move weekly, and a fetched but unmerged
  checkout looks current.

## Before you hand over

Run the tests as CI does: `uv run --with pytest --with pyyaml pytest tests/ -ra`.
