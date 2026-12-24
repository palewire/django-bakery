# Repository instructions

Read and follow [`AGENTS.md`](../AGENTS.md). It is the single source of truth
for how to work in this repository. If this file and `AGENTS.md` disagree,
`AGENTS.md` wins.

- Use the `make` targets instead of calling tools by hand: `make bootstrap` to
  set up, `make check` for quick checks, and `make verify` before you finish.
- Add tests under `tests/` whenever logic changes.
- Write Google-style docstrings for every function, including private ones.
  List every argument, say what is returned or raised, and add an `Examples`
  section that passes as a doctest.
- Make small, focused changes, and keep code, tests, and docs in step.
- Never commit `.env` files or credentials. Ask a person before publishing,
  tagging, releasing, or deploying anything.

When reviewing a pull request, use the `code-review` agent skill in
`.github/skills/`.
