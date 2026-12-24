# Agent Guide

django-bakery is a Django package that renders database-backed views, feeds,
and model pages to static files. It can publish those files to Amazon S3 and
optionally integrates with Celery.

## Repository structure

- `bakery/`: the package and its Django management commands.
- `bakery/tests/`: the pytest suite and test fixtures.
- `example/`: a small Django project demonstrating the package.
- `docs/`: the Sphinx/MyST documentation site.
- `scripts/`: maintainer and checkout tooling.
- `pyproject.toml`: package metadata and tool configuration.
- `Makefile`: common development and verification commands.

The package supports Python 3.11 and newer and Django 5.2 through 6.1.
Keep public behavior, documentation, and tests aligned when making changes.

## Development workflow

Use the existing project environment or prepare a checkout with:

```sh
make bootstrap
```

The bootstrap uses Git metadata to identify the primary checkout. In a linked
worktree it links the primary checkout's ignored `.env` when one exists and
creates `.env.worktree` with a stable `WORKTREE_ID`, preserving any local
settings. Applications should load `.env` first and `.env.worktree` second when
dotenv support is used.

Useful checks are:

```sh
make check       # lint, formatting, typing, dependency, and workflow checks
make test        # pytest suite
make docs-check  # strict Sphinx build
make verify      # complete local verification
make hooks       # all pre-commit hooks
```

### Lint and type suppressions

`make check` includes `make suppression-check`. It lists every `# noqa`,
`# ty: ignore[...]` and `# type: ignore` comment in the Python files and
compares the list with `scripts/suppression_baseline.json`. It fails when a
suppression is new, or when the baseline lists one that is gone. It never
writes the baseline.

Never add a suppression just to make a check pass. Fix the code first. If one
is truly needed, name the rule and give the reason, for example
`# noqa: S603 - fixed argument list`. To remove entries after cleaning up, run
`uv run python scripts/check_suppression_inventory.py --write-baseline`. To
approve a new one, first get a reviewer to agree, then add `--allow-growth`
and commit the baseline in the same pull request.

### Agent skills

Skills live in `.github/skills/<name>/SKILL.md` (`code-review` and
`work-safely`). `make link-skills`, which `make bootstrap` also runs, links
`.claude/skills` to that folder. The Validate agent skills workflow checks the
layout with `gh skill publish .github/skills --dry-run`, which publishes
nothing.

Use `make fix` or `make format` only when source changes are intended.
Do not commit build output, virtual environments, environment files, or
credentials. Do not edit generated lockfiles by hand.

## Worktrees and parallel agents

Start new work from `origin/main`: run `git fetch origin main`, then
`git worktree add -b my-branch ../my-repo-my-branch origin/main`, then
`make bootstrap`. Never branch from a stale local `main`, and do not use
`git stash`; make a temporary commit instead. After a pull request merges,
remove its worktree and branch; `make prune-worktrees` lists the ones that are
safe to remove (`ARGS=--apply` removes them).

Edit only the current checkout. Do not modify the primary checkout or sibling
worktrees, and avoid broad reset or clean operations. Coordinate changes to
shared configuration and lockfiles. Tests that use external resources must
use worktree-specific databases, ports, caches, or containers.

## Documentation

Document user-facing behavior in `docs/` and run `make docs-check`. The
documentation is Markdown rendered by Sphinx with the Palewire theme. Keep
project-specific deployment details and examples intact; use host-specific
linkcheck exclusions only for reproducibly unstable URLs.

## Changelog and releases

Add user-facing changes to the appropriate `Unreleased` section in
`CHANGELOG.md`. Follow `RELEASING.md` for versioning, package builds, and
publishing. Agents may prepare release notes and run checks, but must not
create tags, GitHub releases, documentation deployments, or package
publications without explicit human approval.
