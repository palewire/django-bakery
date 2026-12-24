---
name: code-review
description: Review pull requests for correctness and risks. Use for every pull request code review in this repository.
---

# Code review

Report only problems you are confident about and that this pull request
introduced. Do not report style preferences, guesses, or problems that were
already there before the change.

## Before you review

1. Read the pull request description and any linked issue to learn what the
   change is meant to do.
2. Read `AGENTS.md` for this project's rules.
3. Follow the changed code to the places that use it before calling it a bug.

## What to check

- **Correctness.** Does the code do what the description says? Look at empty
  input, missing values, and the edges of ranges.
- **Tests.** A change to logic should come with tests that cover the new
  behavior and its important failure cases. Do not ask for tests when only
  documentation or configuration changed.
- **Safety.** Look for secrets in the diff, work that publishes or deletes
  something outside the repository, and failures that are swallowed silently.
- **Docs.** User-facing changes should update the documentation and, when the
  project asks for it, `CHANGELOG.md`.

## How to comment

Say what input or situation triggers the problem, what goes wrong, and the
smallest fix you would suggest. Make one comment per root cause.
