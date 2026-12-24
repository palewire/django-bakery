"""Stop lint and type-check suppressions from growing without review.

The script finds every comment that silences Ruff (``# noqa``) or ty
(``# ty: ignore[...]``, ``# type: ignore``) and compares the list with the
checked-in ``scripts/suppression_baseline.json``. The check fails when a
suppression is new or when the baseline lists one that no longer exists. It
never writes the baseline. ``--write-baseline`` can shrink the file, and adding
entries also needs ``--allow-growth``, which is meant for additions a reviewer
has agreed to.

Pyright comments are not tracked because this template does not use Pyright.
Add it here if a project adopts it.

Write the reason after the rule so reviewers can see why it is needed::

    subprocess.run(command)  # noqa: S603 - fixed argument list
"""

from __future__ import annotations

import io
import json
import os
import re
import tokenize
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import click

ROOT = Path(__file__).resolve().parents[1]
BASELINE = Path(__file__).with_name("suppression_baseline.json")
SKIPPED_FOLDERS = {
    "build",
    "dist",
    "node_modules",
    "__pycache__",
    "_build",
    "venv",
    "env",
    "ENV",
}
GROWTH_MESSAGE = (
    "New suppression entries require --allow-growth and reviewer agreement."
)

NOQA = re.compile(
    r"^(?:ruff:\s*)?noqa(?:\s*:\s*(?P<rules>[A-Za-z]+\d+(?:[,\s]+[A-Za-z]+\d+)*),?)?"
    r"(?:\s+(?P<reason>.*))?$",
    re.IGNORECASE,
)
# After the directive, anything separated by whitespace counts as the reason,
# with or without a leading " - ".
TY_IGNORE = re.compile(
    r"^ty:\s*ignore(?P<all>-all)?(?:\[(?P<rules>[^\]]+)\])?(?:\s+(?P<reason>.*))?$",
    re.IGNORECASE,
)
TYPE_IGNORE = re.compile(
    r"^type:\s*ignore(?:\[(?P<rules>[^\]]+)\])?(?:\s+(?P<reason>.*))?$",
    re.IGNORECASE,
)

Key = tuple[str, str, str, str]


@dataclass(frozen=True)
class Suppression:
    """One rule silenced by one comment.

    Attributes:
        path: File path relative to the project root.
        line: Line number, shown in the report only.
        tool: ``ruff`` or ``ty``.
        rule: The silenced rule, or ``unscoped`` when none is named.
        reason: The written reason, or an empty string when there is none.
    """

    path: str
    line: int
    tool: str
    rule: str
    reason: str

    def key(self) -> Key:
        """Return what the baseline records, which leaves out the line number.

        Returns:
            The path, tool, rule and reason.

        Examples:
            >>> Suppression("a.py", 3, "ruff", "S603", "fixed list").key()
            ('a.py', 'ruff', 'S603', 'fixed list')
        """
        return (self.path, self.tool, self.rule, self.reason)


def parse_comment(path: str, line: int, comment: str) -> list[Suppression]:
    """Find the suppressions in one comment.

    A comment can hold several parts separated by ``#``, such as
    ``# fmt: skip # noqa: E501``. Each part is checked on its own.

    Args:
        path: File path to record.
        line: Line number to record.
        comment: The comment text, including its leading ``#``.

    Returns:
        One entry per silenced rule. Empty if the comment suppresses nothing.

    Examples:
        >>> found = parse_comment("a.py", 1, "# noqa: S603, S607 - fixed list")
        >>> [(item.tool, item.rule, item.reason) for item in found]
        [('ruff', 'S603', 'fixed list'), ('ruff', 'S607', 'fixed list')]
        >>> parse_comment("a.py", 1, "# ty: ignore[invalid-argument-type]")[0].reason
        ''
        >>> parse_comment("a.py", 1, "# type: ignore")[0].rule
        'unscoped'
        >>> parse_comment("a.py", 1, "# type: ignore[assignment] legacy workaround")[
        ...     0
        ... ].reason
        'legacy workaround'
        >>> parse_comment("a.py", 1, "# ty: ignore-all[unresolved-import]")[0].rule
        'unresolved-import'
        >>> parse_comment("a.py", 1, "# noqa: E501 long url")[0].reason
        'long url'
        >>> parse_comment("a.py", 1, "# explains why noqa is rare")
        []
    """
    found = []
    for part in comment.split("#"):
        part = part.strip()
        for tool, pattern in (("ruff", NOQA), ("ty", TY_IGNORE), ("ty", TYPE_IGNORE)):
            match = pattern.match(part)
            if not match:
                continue
            rules = [
                rule for rule in re.split(r"[,\s]+", match.group("rules") or "") if rule
            ]
            reason = (match.group("reason") or "").strip()
            if tool in ("ty", "ruff"):
                reason = re.sub(r"^-\s+", "", reason)
            found.extend(
                Suppression(path, line, tool, rule, reason)
                for rule in rules or ["unscoped"]
            )
            break
    return found


def scan(root: Path) -> list[Suppression]:
    """Find every suppression in the project's Python files.

    Only real comments count. Text that looks like a suppression inside a
    string or docstring is ignored. Hidden folders, virtual environments and
    build output are skipped.

    Args:
        root: The project folder to scan.

    Returns:
        The suppressions, ordered by path and line.

    Examples:
        >>> import tempfile
        >>> with tempfile.TemporaryDirectory() as folder:
        ...     _ = (Path(folder) / "a.py").write_text("x = 1  # noqa: E501 - long")
        ...     [item.rule for item in scan(Path(folder))]
        ['E501']
    """
    found = []
    for folder, subfolders, files in os.walk(root):
        # Prune before descending so skipped folders are never walked.
        subfolders[:] = sorted(
            name
            for name in subfolders
            if not name.startswith(".")
            and name not in SKIPPED_FOLDERS
            and not (Path(folder) / name / "pyvenv.cfg").exists()
        )
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            source = path.read_text(encoding="utf-8")
            for token in tokenize.generate_tokens(io.StringIO(source).readline):
                if token.type == tokenize.COMMENT:
                    found.extend(parse_comment(relative, token.start[0], token.string))
    return sorted(found, key=lambda item: (item.path, item.line))


def count(suppressions: list[Suppression]) -> Counter[Key]:
    """Count suppressions that share a path, tool, rule and reason.

    Args:
        suppressions: The suppressions to count.

    Returns:
        How many times each key appears.

    Examples:
        >>> item = Suppression("a.py", 1, "ruff", "E501", "")
        >>> count([item, item])[("a.py", "ruff", "E501", "")]
        2
    """
    return Counter(item.key() for item in suppressions)


def load_baseline(path: Path) -> Counter[Key]:
    """Read the baseline file.

    Args:
        path: The JSON baseline file.

    Returns:
        The recorded count for each key.

    Examples:
        >>> import tempfile
        >>> with tempfile.TemporaryDirectory() as folder:
        ...     target = Path(folder) / "baseline.json"
        ...     write_baseline(target, Counter({("a.py", "ruff", "E501", "long"): 2}))
        ...     load_baseline(target)
        Counter({('a.py', 'ruff', 'E501', 'long'): 2})
    """
    entries = json.loads(path.read_text(encoding="utf-8"))["entries"]
    return Counter(
        {
            (entry["path"], entry["tool"], entry["rule"], entry["reason"]): entry[
                "count"
            ]
            for entry in entries
        }
    )


def write_baseline(path: Path, counts: Counter[Key]) -> None:
    """Write the baseline file in a stable order.

    Args:
        path: The JSON baseline file to write.
        counts: How many times each key appears.

    Examples:
        >>> import tempfile
        >>> with tempfile.TemporaryDirectory() as folder:
        ...     target = Path(folder) / "baseline.json"
        ...     write_baseline(target, Counter({("a.py", "ruff", "E501", ""): 1}))
        ...     '"count": 1' in target.read_text()
        True
    """
    entries = [
        {
            "path": key[0],
            "tool": key[1],
            "rule": key[2],
            "reason": key[3],
            "count": number,
        }
        for key, number in sorted(counts.items())
    ]
    path.write_text(json.dumps({"entries": entries}, indent=2) + "\n", encoding="utf-8")


def describe(key: Key, number: int) -> str:
    """Describe one entry in plain language.

    Args:
        key: The path, tool, rule and reason.
        number: How many times the entry appears or changed.

    Returns:
        A one-line description.

    Examples:
        >>> describe(("a.py", "ruff", "S603", "fixed list"), 1)
        '  a.py: ruff S603 (fixed list) x1'
        >>> describe(("a.py", "ty", "unscoped", ""), 2)
        '  a.py: ty unscoped (no reason written) x2'
    """
    path, tool, rule, reason = key
    return f"  {path}: {tool} {rule} ({reason or 'no reason written'}) x{number}"


def show(heading: str, entries: Counter[Key]) -> None:
    """Print a heading and then one line per entry.

    Args:
        heading: The line to print first.
        entries: The entries to list.

    Examples:
        >>> show("Added:", Counter({("a.py", "ruff", "E501", "long"): 1}))
        Added:
          a.py: ruff E501 (long) x1
    """
    click.echo(heading)
    for key, number in sorted(entries.items()):
        click.echo(describe(key, number))


@click.command()
@click.option(
    "--root",
    type=click.Path(file_okay=False, path_type=Path),
    default=ROOT,
    help="Project folder to scan.",
)
@click.option(
    "--baseline",
    type=click.Path(dir_okay=False, path_type=Path),
    default=BASELINE,
    help="Baseline JSON file.",
)
@click.option(
    "--write-baseline",
    "write_baseline_flag",
    is_flag=True,
    help="Update the baseline. Shrinking is free; adding needs --allow-growth.",
)
@click.option(
    "--allow-growth",
    is_flag=True,
    help="With --write-baseline, record new entries a reviewer has approved.",
)
@click.pass_context
def main(
    ctx: click.Context,
    root: Path,
    baseline: Path,
    write_baseline_flag: bool,
    allow_growth: bool,
) -> None:
    """Fail when lint or type-check suppressions grow beyond the baseline.

    Args:
        ctx: The click context, used to set the exit code.
        root: Project folder to scan.
        baseline: Baseline JSON file.
        write_baseline_flag: Update the baseline instead of only checking.
        allow_growth: Let the update add new entries.

    Raises:
        click.UsageError: If ``--allow-growth`` is used without ``--write-baseline``.

    Examples:
        >>> from click.testing import CliRunner
        >>> result = CliRunner().invoke(main, ["--help"])
        >>> result.exit_code
        0
        >>> "--allow-growth" in result.output
        True
    """
    if allow_growth and not write_baseline_flag:
        raise click.UsageError(
            "--allow-growth only works together with --write-baseline."
        )

    current = count(scan(root))
    recorded = load_baseline(baseline) if baseline.exists() else Counter()
    added = current - recorded
    stale = recorded - current

    if write_baseline_flag:
        if added and not allow_growth:
            show("These suppressions are not in the baseline:", added)
            click.echo(GROWTH_MESSAGE)
            ctx.exit(1)
        write_baseline(baseline, current)
        click.echo(f"Wrote {baseline} with {sum(current.values())} suppressions.")
        return

    if not baseline.exists():
        click.echo(
            f"There is no baseline at {baseline}. Create it with --write-baseline --allow-growth."
        )
        ctx.exit(1)
    if added:
        show("These suppressions are not in the baseline:", added)
        click.echo(GROWTH_MESSAGE)
    if stale:
        show("The baseline lists suppressions that no longer exist:", stale)
        click.echo("Shrink the baseline with --write-baseline.")
    if added or stale:
        ctx.exit(1)
    click.echo(f"No new suppressions ({sum(current.values())} in the baseline).")


if __name__ == "__main__":
    main()
