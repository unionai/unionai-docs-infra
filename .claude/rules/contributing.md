# Contributing to unionai-docs-infra

Applies to every change in this repo.

## With the Docsy plugin, changes on GitHub go through Docsy

If the Docsy plugin is installed (its tools are named `mcp__plugin_docsy_docsy__*`), every change on
GitHub to `unionai-docs`, `unionai-docs-infra` or `unionai-examples` goes through Docsy's tools, never
`gh` or `git push`. That covers opening a PR (`open_pr`), pushing to one (`push_files`, `edit_pr`),
commenting, marking ready, merging (`merge_pr`) and dispatching a cut (`run_workflow`). Docsy acts
with its own GitHub App, signs off its commits, and logs on the PR who directed each action. The
plugin's guard redirects the `gh` and `git push` forms to these tools.

The rest of the work stays local. Work in this repo's own clone, not through the submodule inside a
`unionai-docs` checkout. Read from `origin/main`, edit in a worktree branched off it
(`git worktree add -b <you>/<topic> ../unionai-docs-infra-<topic> origin/main`), and run the tests
there (`uv run --with pytest --with pyyaml pytest tests/ -ra`). Then hand Docsy the finished files.

Docsy can't edit a file over 1 MB in place, and `redirects.csv` is one. Ask the person before using
`gh` for it.

Without the plugin, use git and `gh` as usual, following the rules below.

## What a merge needs

**`pytest` is the required status check on `main`**, so run the tests before handing over. PRs
merge by squash only. Sign off commits (`git commit -s`) as in `unionai-docs`, where "Check DCO"
is required; Docsy signs off its own.

## One line, `main`

This repo has no `v1` branch: `unionai-docs` `main` (v2) and `v1` both pin commits of `main`. Never
commit directly to it; branch first.

## A merge here ships nothing until a pointer moves

`unionai-docs` pins this repo by commit, and bumping that pointer is the promotion gate that ships
infra to production. A merged change is live only once a `unionai-docs` branch bumps its pointer:
`main` for v2, `v1` for v1. Bumping is a deliberate act in `unionai-docs`, never a side effect.

## A local checkout is not evidence until you fetch

These repos move weekly and clones drift silently. Read from `origin/main` —
`git show origin/main:path`, `git grep pat origin/main -- path` — not the working tree. Fetching
alone does not move `HEAD`, so a fetched-but-unmerged checkout looks exactly like a current one.
