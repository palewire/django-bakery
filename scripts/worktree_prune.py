"""List old git worktrees that are safe to remove, and remove them if asked.

A worktree is a candidate for removal only when all of these are true:

* It is not the main checkout and not the one you are running in.
* It sits next to the main checkout (a sibling folder). Worktrees kept in other
  tools' folders are listed but never offered for removal.
* It has no uncommitted changes. Untracked files count as changes.
* It has no commits that exist only on this computer.
* Its branch is merged into ``origin/main`` (directly, or by a merged GitHub
  pull request, which catches squash merges), or its remote branch is gone.

By default this only lists. Nothing is removed unless you pass ``--apply`` and
answer "yes". The safety checks run again just before each removal, and
``--yes`` only skips the questions, never the checks. Local branches are deleted
with ``git branch -d`` (never ``-D``). Remote branches are never touched. This
script never uses ``git stash``, ``git reset`` or ``git clean``.

Run it from any checkout of the repository::

    make prune-worktrees
    make prune-worktrees ARGS=--apply
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


class PruneError(Exception):
    """A problem that should stop the tool with a plain message."""


def run_command(
    cwd: Path, argv: list[str], timeout: float | None = None
) -> subprocess.CompletedProcess[str]:
    """Run one command without a shell and return the finished process.

    Every ``git`` and ``gh`` call in this script goes through here, so the one
    place that starts a process is easy to review. The program is looked up on
    the path and run by its full path.

    Args:
        cwd: Folder to run the command in.
        argv: The program name followed by its arguments.
        timeout: Seconds to wait, or None to wait for as long as it takes.

    Returns:
        The completed process, with text output captured. A failing command
        gives a nonzero ``returncode`` instead of an error.

    Raises:
        FileNotFoundError: The program is not installed.

    Examples:
        >>> run_command(Path("."), ["git", "--version"]).returncode
        0
    """
    program = shutil.which(argv[0])
    if program is None:
        raise FileNotFoundError(argv[0])
    return subprocess.run(  # noqa: S603 - fixed git and gh argument lists, no shell
        [program, *argv[1:]],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def run_git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run a git command and return the finished process, even on failure.

    Args:
        cwd: Folder to run git in.
        *args: Arguments after ``git``.

    Returns:
        The completed process, with text output captured.

    Examples:
        >>> run_git(Path("."), "--version").returncode
        0
    """
    return run_command(cwd, ["git", *args])


def find_merged_pr(
    cwd: Path, branch: str, base_branch: str = "main"
) -> tuple[int, str] | None:
    """Ask GitHub for a pull request from a branch that was merged into the base.

    Only a pull request that targeted ``base_branch`` counts. One merged into a
    release or stacked branch says nothing about whether the work reached the
    base.

    Args:
        cwd: Folder inside the repository, so ``gh`` knows which one.
        branch: Local branch name.
        base_branch: Name of the branch the pull request must have been merged
            into, such as ``main``.

    Returns:
        The pull request number and the commit it was merged from, or None when
        there is no such pull request or ``gh`` is missing or fails.
    """
    try:
        result = run_command(
            cwd,
            [
                "gh",
                "pr",
                "list",
                "--state",
                "merged",
                "--head",
                branch,
                "--base",
                base_branch,
                "--json",
                "number,headRefOid",
                "--limit",
                "1",
            ],
            timeout=30,
        )
        rows = json.loads(result.stdout) if result.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if not rows:
        return None
    return int(rows[0]["number"]), str(rows[0]["headRefOid"])


@dataclass
class Worktree:
    """One entry from ``git worktree list``, plus the verdict about it.

    Attributes:
        path: Folder of the worktree.
        branch: Local branch name, or None when the head is detached.
        locked: True when git has the worktree locked.
        verdict: ``"candidate"`` or ``"kept"``.
        reason: Plain-language reason for the verdict.

    Examples:
        >>> Worktree(Path("/tmp/x"), "work").verdict
        'kept'
    """

    path: Path
    branch: str | None
    locked: bool = False
    verdict: str = "kept"
    reason: str = ""

    @property
    def is_candidate(self) -> bool:
        """Whether this worktree passed every safety check.

        Returns:
            True for a candidate.

        Examples:
            >>> Worktree(Path("/tmp/x"), "work", verdict="candidate").is_candidate
            True
        """
        return self.verdict == "candidate"


class Pruner:
    """Judges the worktrees of one repository and removes the safe ones.

    Args:
        start: Any folder inside the repository, usually the current folder.
        base: The branch other branches are compared with.

    Raises:
        PruneError: If ``start`` is not inside a git repository.
    """

    def __init__(self, start: Path, base: str = "origin/main") -> None:
        """Remember where we are and find the main checkout.

        Args:
            start: Any folder inside the repository.
            base: The branch other branches are compared with.

        Raises:
            PruneError: If ``start`` is not inside a git repository.
        """
        self.base = base
        top = run_git(start, "rev-parse", "--show-toplevel")
        if top.returncode != 0:
            msg = "Not inside a git repository."
            raise PruneError(msg)
        self.current = Path(top.stdout.strip()).resolve()
        self.worktrees = self.list_worktrees()
        self.main = self.worktrees[0].path

    def list_worktrees(self) -> list[Worktree]:
        """Read every worktree from git, main checkout first.

        Returns:
            One ``Worktree`` per entry, not yet judged.
        """
        # -z separates fields with NUL and prints paths as they are, so names
        # with non-ASCII letters or odd characters are not quoted.
        out = run_git(self.current, "worktree", "list", "--porcelain", "-z").stdout
        found: list[Worktree] = []
        fields: dict[str, str] = {}
        # A blank field marks the end of one worktree's record.
        for field in [*out.split("\0"), ""]:
            if field:
                key, _, value = field.partition(" ")
                fields[key] = value
                continue
            if "worktree" in fields:
                branch = fields.get("branch", "").removeprefix("refs/heads/") or None
                found.append(
                    Worktree(
                        Path(fields["worktree"]).resolve(),
                        branch,
                        locked="locked" in fields,
                    )
                )
            fields = {}
        return found

    def remote_branch_is_gone(self, branch: str) -> bool:
        """Check whether a branch was pushed and its remote copy was deleted.

        This is true only when the branch has an upstream set and that upstream
        no longer exists, and no remote branch with the same name exists. A
        branch that was never given an upstream is not "gone": it may simply
        never have been pushed.

        Args:
            branch: Local branch name.

        Returns:
            True if the configured upstream is confirmed missing.
        """
        upstream = run_git(
            self.main,
            "for-each-ref",
            "--format=%(upstream)",
            f"refs/heads/{branch}",
        ).stdout.strip()
        if not upstream:
            return False
        shown = run_git(self.main, "show-ref", "--verify", "--quiet", upstream)
        if shown.returncode == 0:
            return False
        out = run_git(
            self.main, "for-each-ref", "--format=%(refname)", "refs/remotes"
        ).stdout
        return not any(
            ref.split("/", 3)[-1] == branch for ref in out.splitlines() if ref
        )

    def base_branch_name(self) -> str:
        """Name the base branch the way GitHub knows it.

        ``origin/main`` becomes ``main``, but only when ``origin/main`` is a
        remote-tracking branch. A local branch such as ``release/1.0`` is kept
        whole.

        Returns:
            The branch name to give ``gh pr list --base``.
        """
        remote = run_git(
            self.main, "show-ref", "--verify", "--quiet", f"refs/remotes/{self.base}"
        )
        if remote.returncode == 0:
            return self.base.split("/", 1)[-1]
        return self.base

    def judge(self, wt: Worktree) -> Worktree:
        """Run every safety check on one worktree and record the verdict.

        Args:
            wt: The worktree to judge. It is updated in place.

        Returns:
            The same worktree, with ``verdict`` and ``reason`` filled in.
        """

        def keep(reason: str) -> Worktree:
            wt.verdict, wt.reason = "kept", f"kept: {reason}"
            return wt

        if wt.path == self.main:
            return keep("this is the main checkout")
        if wt.path == self.current:
            return keep("you are working in it right now")
        if wt.path.parent != self.main.parent:
            return keep(
                "it lives outside this repository's folder and belongs to another tool"
            )
        if wt.locked:
            return keep("git has it locked")
        if not wt.path.is_dir():
            return keep("its folder is missing (run git worktree prune)")
        if wt.branch is None:
            return keep("it has no branch (detached head)")
        # Ask for untracked files by name, so a status.showUntrackedFiles=no
        # setting cannot hide them.
        status = run_git(wt.path, "status", "--porcelain", "--untracked-files=all")
        if status.returncode != 0:
            return keep("git could not read its status")
        if status.stdout.strip():
            return keep("has uncommitted changes or untracked files")

        tip = run_git(wt.path, "rev-parse", "HEAD").stdout.strip()
        ancestor = run_git(self.main, "merge-base", "--is-ancestor", tip, self.base)
        merged_in_base = ancestor.returncode == 0
        pr = (
            None
            if merged_in_base
            else find_merged_pr(self.main, wt.branch, self.base_branch_name())
        )
        pr_covers_tip = pr is not None and pr[1] == tip

        only_here = run_git(
            self.main, "rev-list", "--count", tip, "--not", "--remotes"
        ).stdout.strip()
        if only_here != "0" and not pr_covers_tip:
            return keep("has commits that were never pushed")

        if merged_in_base:
            reason = f"candidate: branch is merged into {self.base}"
        elif pr is not None:
            if not pr_covers_tip:
                return keep(f"PR #{pr[0]} was merged but the branch has newer commits")
            reason = f"candidate: branch merged by PR #{pr[0]}"
        elif self.remote_branch_is_gone(wt.branch):
            reason = "candidate: its remote branch is gone"
        else:
            return keep("branch is not merged yet")
        wt.verdict, wt.reason = "candidate", reason
        return wt

    def judge_all(self) -> list[Worktree]:
        """Judge every worktree.

        Returns:
            All worktrees, each with a verdict.
        """
        return [self.judge(wt) for wt in self.worktrees]

    def remove(self, wt: Worktree) -> str:
        """Remove a worktree and its local branch, checking safety again first.

        Args:
            wt: A worktree that was judged a candidate.

        Returns:
            A plain-language line saying what happened.

        Raises:
            PruneError: If git refuses to remove the worktree.
        """
        # Read the worktree list again: the folder may have been switched to
        # another branch while the person was answering the question.
        fresh = next((w for w in self.list_worktrees() if w.path == wt.path), None)
        if fresh is None:
            return f"skipped {wt.path.name}: it no longer exists"
        if fresh.branch != wt.branch:
            return f"skipped {wt.path.name}: its branch changed to {fresh.branch}"
        wt = self.judge(fresh)
        if not wt.is_candidate or wt.branch is None:
            return f"skipped {wt.path.name}: {wt.reason}"
        # No --force: git itself refuses a worktree with changes in it.
        done = run_git(self.main, "worktree", "remove", str(wt.path))
        if done.returncode != 0:
            msg = f"git would not remove {wt.path}: {done.stderr.strip()}"
            raise PruneError(msg)
        branch = run_git(self.main, "branch", "-d", wt.branch)
        if branch.returncode != 0:
            return (
                f"removed {wt.path.name}; kept local branch {wt.branch} "
                f"(git says it is not fully merged)"
            )
        return f"removed {wt.path.name} and local branch {wt.branch}"


def confirm(question: str) -> bool:
    """Ask a yes or no question on the terminal.

    Args:
        question: The text to show.

    Returns:
        True only when the answer starts with "y" or "Y".
    """
    try:
        answer = input(f"{question} [y/N] ")
    except EOFError:
        return False
    return answer.strip().lower().startswith("y")


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser.

    Returns:
        The parser for ``--apply``, ``--yes`` and ``--base``.

    Examples:
        >>> build_parser().parse_args(["--apply"]).apply
        True
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Remove candidates after you confirm. Without it, only list.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="With --apply, skip the questions. The safety checks still run.",
    )
    parser.add_argument(
        "--base",
        default="origin/main",
        help="Branch that work must be merged into (default: %(default)s).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """List old worktrees that are safe to remove, and remove them if asked.

    Args:
        argv: Command-line arguments, or None to read them from the terminal.

    Returns:
        The exit code: 0 for success, 1 for a problem.

    Examples:
        >>> main(["--base", "origin/main", "--help"])  # doctest: +SKIP
    """
    args = build_parser().parse_args(argv)
    try:
        pruner = Pruner(Path.cwd(), args.base)
        worktrees = pruner.judge_all()
        for wt in worktrees:
            print(f"{wt.path}\n    [{wt.branch or 'no branch'}] {wt.reason}")
        candidates = [wt for wt in worktrees if wt.is_candidate]
        print(f"\n{len(candidates)} of {len(worktrees)} worktrees can be removed.")
        if not args.apply:
            if candidates:
                print(
                    "Nothing was removed. Run again with ARGS=--apply to remove them."
                )
            return 0
        for wt in candidates:
            if args.yes or confirm(f"Remove {wt.path} and branch {wt.branch}?"):
                print(pruner.remove(wt))
            else:
                print(f"left {wt.path.name} alone")
    except PruneError as error:
        print(f"Error: {error}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
