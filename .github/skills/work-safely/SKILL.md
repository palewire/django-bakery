---
name: work-safely
description: Decide what is safe to run. Use before any command that could publish, deploy, release, upload, or delete, and whenever credentials look missing.
---

# Work safely

Most commands only change files in your checkout. Some change things outside
your computer. This skill says when to stop and ask a person first.

## Stop and ask before

- publishing a package, a document site, or anything else to the public;
- creating tags or releases;
- deploying, or changing a cloud service or its settings;
- running a command that needs credentials you do not have;
- deleting or overwriting work you did not create;
- changing repository settings, branch rules, or secrets.

## Always

- **Preview first.** If a command has a dry-run or preview option, use it
  before the real run, and tell the person what the preview showed.
- **Credentials.** Never print them or commit them. If one is missing, stop,
  say which one, and note it in the pull request. Do not guess or borrow one.
- **Never copy a `.env` file** from one checkout to another.
- **Stay in your checkout.** Edit only the folder you were given.

## After a run

Run `git status` and discard changes you did not mean to make. In the pull
request, list the commands you ran and say which were previews.
