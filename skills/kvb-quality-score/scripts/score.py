#!/usr/bin/env kvb-quality-python
"""
Args:
    --fix: fix confidence in percent, 0 to 100.
    --break: break risk in percent, 0 to 100.
    --efficiency: tokens in percent above 0, from measure.py of kvb-quality-performance
        or the skill-token count; `-` when not measured or not relevant, `new` when
        the change has no base. Both count as 100 in the score.
    --speed: velocity in percent above 0, from measure.py of kvb-quality-performance;
        `-` or `new` as for --efficiency.
    --security: security in percent, 0 to 100, from security.py of kvb-quality-security;
        `~<n>` for a value from a review by hand.
    --critical: count of critical security findings.
    --legal: legal in percent, 0 to 100, `legal` of `quality check --json`;
        `~<n>` when it includes review findings or unchecked dependencies; `-` from a
        caller that measures none, counts as 100 and leaves the gate line.
    --legal-blockers: count of legal blockers, `legal_blockers` of `quality check --json`.
    --architecture: architecture in percent, 0 to 100, `architecture` of
        `quality check --json`; `-` as for --legal.
    --ux: UX in percent, 0 to 100, from the `ux.*` rules and the `ux` lens of
        kvb-quality-review; `~<n>` when it includes lens findings; left out it
        shows `–` and the score is unchanged; under 100 the gate asks.
    --branch, --history: awareness in percent, 0 to 100, from `aware.py score` of
        kvb-git-merge-fix; left out each shows `–`; under 80 the gate asks.
    --branch-match <branch>:<path>, --history-match "<sha> <why>": with its value,
        the match behind it, named in the note and the gate line.
    --note <metric>=<text>: a note on one metric key of ../labels.json, at most one
        per metric, one line of text; repeatable.
    --message-block: print the block and append one row to the score journal of
        journal.py; a failed append prints one stderr line and keeps the exit code.
    --commit-table <repo>: print `📁 Worktree:`, `🌿 Branch:` and `📊 Diff stat:` of
        that repository's staged change above the block.
    --commit <sha>: with --commit-table, the diff stat of that commit instead of
        the staged one and a `🔖 Commit:` line; appends one row with the full sha
        and the commit time to the score journal unless it holds one for that
        remote and sha, so the hub counts the commit once.
    --value <n:n|?>: a `💰 Value:` line after security, the cost:value quotient of
        the skill-token count, `?` when unknown. It changes neither score nor gate.
    --pr-table: the block as a markdown table with each value's meaning, see ../tables.md.
    --commits <base>..<head>: with --pr-table, a per-commit table of that range, see ../tables.md.

Output:
    Labels and emojis: from ../labels.json.
    The block: `Metrics:`, one `<emoji> <Label>: <value>` line per metric, legal
    and architecture before the score, a note's marker (¹, ², ...) after its
    value; with notes a `---` line and one `<marker> <text>` line per note; then
    a blank line and `🚦 Gate: <verdict>`.
    Values: `<n> %`, `~<n> %` for an estimate, `–` for `-`, `new` for `new`.
    Verdict: `✅ <rule met>`, `⚠️ ask: <causes>` or `⛔ do not commit: <causes>`.

Exit codes:
    0 gate passed, 1 fix under 90 or break over 5, 2 usage error, a malformed
    labels.json, a --commit-table repository or --commits range git cannot read, one stderr line
    and nothing on stdout (4 still wins with a critical finding or a legal
    blocker), 3 tokens or velocity over 100 or new, security, legal or
    architecture or ux under 100, or branch or history under 80: ask the operator
    before the commit, 4 a critical
    security finding or a legal blocker: do not commit.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import awareness
from argtypes import (
    BLOCK_EXTRAS,
    DASH,
    METRICS,
    NEW,
    architecture,
    cost,
    count,
    estimate,
    legal,
    note,
    percent,
    worth,
)
from journal import (
    LABEL_ERRORS,
    LABELS,
    append,
    entry,
    git,
    git_read,
    journal_path,
    known,
    load_labels,
    origin,
)
from lead import commit_lines as lead_lines
from prtable import COLUMNS, LOG_FORMAT, commits, names, per_commit, table, well_formed

FIX_MIN = 90
BREAK_MAX = 5
COST_MAX = 100
SAFE = 100
HEAD = "Metrics:"
RULE = "---"
EXTRAS = ("value", "gate", *BLOCK_EXTRAS)
SUPERSCRIPT = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹")


class Scored(NamedTuple):
    """Attributes:
        args: the parsed arguments.
        total: score() of them.
        measured: per key of the block the value as it shows.
        metrics: the metrics of labels.json in block order.
        extras: the extras of labels.json.
        verdict: gate() of them: emoji, verdict text and exit code.
    """

    args: argparse.Namespace
    total: int
    measured: dict
    metrics: dict
    extras: dict
    verdict: tuple[str, str, int]


def number(value: float) -> str:
    return f"{value:g}"


def shown(value: float | str) -> str:
    if value == DASH:
        return "–"
    if value == NEW:
        return NEW
    return f"{number(value)} %"


def factor(value: float | str) -> float:
    return 100 / value if isinstance(value, float) else 1.0


def interface(args: argparse.Namespace) -> float:
    """
    Args:
        args: the parsed arguments.

    Returns:
        The share --ux leaves of the score, 1.0 when the flag was left out.
    """
    return 1.0 if args.ux is None else args.ux[0] / 100


def rate(value: tuple[float, str] | None) -> float:
    """
    Args:
        value: a parsed percentage with its mark, None when it was not measured.

    Returns:
        The percentage that counts in the score, 100 when it was not measured.
    """
    return 100.0 if value is None else value[0]


def rated(value: tuple[float, str] | None) -> str:
    return "–" if value is None else f"{value[1]}{number(value[0])} %"


def score(args: argparse.Namespace) -> int:
    raw = (
        args.fix * (100 - args.risk) / 100 * factor(args.efficiency) * factor(args.speed)
        * args.security[0] / 100 * rate(args.legal) / 100 * rate(args.architecture) / 100 * interface(args)
    )
    return math.floor(min(max(raw, 0.0), 100.0) + 0.5)


def over(name: str, value: float | str) -> str | None:
    if value == NEW:
        return f"{name} {NEW}"
    if isinstance(value, float) and value > COST_MAX:
        return f"{name} {number(value)} % > {COST_MAX}"
    return None


def below(name: str, value: tuple[float, str] | None) -> str | None:
    return f"{name} {rated(value)} < {SAFE}" if rate(value) < SAFE else None


def labels() -> tuple[dict, dict]:
    """
    Returns:
        (metrics, extras) of labels.json; ValueError when its metrics are not
        exactly METRICS, it lacks one of EXTRAS or an entry fails well_formed().
    """
    found = load_labels(LABELS)
    metrics, extras = found["metrics"], found["extras"]
    named = [*metrics.values(), *(extras[key] for key in EXTRAS)]
    if set(metrics) != set(METRICS) or not all(well_formed(item) for item in named):
        raise ValueError(f"needs a string emoji and meaning, a one-word label and a list of one-word former labels for {', '.join(METRICS)} and {', '.join(EXTRAS)}")
    return metrics, extras


def word(items: dict, key: str) -> str:
    return items[key]["label"].lower()


def counted(amount: int, noun: str) -> str:
    return f"{amount} {noun}{'' if amount == 1 else 's'}"


def blockers(args: argparse.Namespace, metrics: dict, extras: dict) -> list[str]:
    found = []
    if args.critical > 0:
        found.append(counted(args.critical, f"critical {word(metrics, 'security')} finding"))
    if args.legal_blockers > 0:
        found.append(counted(args.legal_blockers, f"{word(extras, 'legal')} blocker"))
    return found


def failures(args: argparse.Namespace, metrics: dict) -> list[str]:
    failed = []
    if args.fix < FIX_MIN:
        failed.append(f"{word(metrics, 'fix')} {number(args.fix)} % < {FIX_MIN}")
    if args.risk > BREAK_MAX:
        failed.append(f"{word(metrics, 'break')} {number(args.risk)} % > {BREAK_MAX}")
    return failed


def asks(args: argparse.Namespace, metrics: dict, extras: dict) -> list[str]:
    causes = (
        over(word(metrics, "tokens"), args.efficiency),
        over(word(metrics, "velocity"), args.speed),
        below(word(metrics, "security"), args.security),
        below(word(extras, "legal"), args.legal),
        below(word(extras, "architecture"), args.architecture),
        below(word(extras, "ux"), args.ux),
        awareness.below(word(extras, "branch"), args.branch, args.branch_match),
        awareness.below(word(extras, "history"), args.history, args.history_match),
    )
    return [text for text in causes if text]


def safe(args: argparse.Namespace, metrics: dict, extras: dict) -> str:
    """
    Args:
        args: the parsed arguments.
        metrics: the metrics of labels.json.
        extras: the extras of labels.json.

    Returns:
        `security, legal and architecture`, without the ones not measured.
    """
    measured = [word(extras, key) for key in ("legal", "architecture") if getattr(args, key) is not None]
    *first, last = [word(metrics, "security"), *measured]
    return f"{', '.join(first)} and {last}" if first else last


def gate(args: argparse.Namespace, metrics: dict, extras: dict) -> tuple[str, str, int]:
    stopped = blockers(args, metrics, extras)
    if stopped:
        return "⛔", f"do not commit: {', '.join(stopped)}", 4
    failed = failures(args, metrics)
    causes = [*failed, *asks(args, metrics, extras)]
    if causes:
        return "⚠️", f"ask: {', '.join(causes)}", 1 if failed else 3
    rule = f"{safe(args, metrics, extras)} {SAFE} %"
    return "✅", f"{FIX_MIN}/{BREAK_MAX}, {word(metrics, 'tokens')} and {word(metrics, 'velocity')} <= {COST_MAX}, {rule}", 0


def label(item: dict) -> str:
    return f"{item['emoji']} {item['label']}"


def order(scored: Scored) -> list[str]:
    keys = []
    for key in scored.metrics:
        keys.extend(name for name in BLOCK_EXTRAS if scored.extras[name].get("before") == key)
        keys.append(key)
    keys.extend(name for name in BLOCK_EXTRAS if name not in keys)
    if scored.args.value:
        keys.insert(keys.index("security") + 1, "value")
    return keys


def rows(scored: Scored) -> tuple[list[tuple[dict, str]], list[str]]:
    """Args:
        scored: the scored change.

    Returns:
        (per value of the block its label entry and shown value, a note's
        marker after it; one `<marker> <text>` line per note).
    """
    notes = dict(scored.args.note)
    found, footer = [], []
    for key in order(scored):
        item = scored.metrics.get(key) or scored.extras[key]
        value = scored.measured[key]
        if key in notes:
            mark = str(len(footer) + 1).translate(SUPERSCRIPT)
            value = f"{value} {mark}"
            footer.append(f"{mark} {notes[key]}")
        found.append((item, value))
    return found, footer


def verdict_text(scored: Scored) -> str:
    emoji, verdict, _ = scored.verdict
    return f"{emoji} {verdict}"


def block(scored: Scored) -> str:
    found, footer = rows(scored)
    lines = [HEAD, *(f"{label(item)}: {value}" for item, value in found)]
    if footer:
        lines.extend((RULE, *footer))
    return "\n".join((*lines, "", f"{label(scored.extras['gate'])}: {verdict_text(scored)}"))


def pr_table(scored: Scored) -> int:
    found, footer = rows(scored)
    found.append((scored.extras["gate"], verdict_text(scored)))
    parts = [table(["Metric", "Value", "Meaning"], [[label(item), value, item["meaning"]] for item, value in found])]
    if footer:
        parts.append("\n".join(footer))
    code = scored.verdict[2]
    if scored.args.commits:
        try:
            log = git(Path.cwd(), "log", "--reverse", LOG_FORMAT, scored.args.commits, "--")
            listed = commits(log, names(scored.metrics, scored.extras))
        except LookupError as error:
            print(f"score: {error}", file=sys.stderr)
            return 4 if code == 4 else 2
        if len(listed) > 1:
            heads = [label(scored.metrics.get(key) or scored.extras[key]) for key in COLUMNS]
            parts.append(per_commit(listed, heads))
    print("\n\n".join(parts), flush=True)
    return code


def displayed(args: argparse.Namespace, total: int) -> dict:
    return {
        "fix": f"{number(args.fix)} %", "break": f"{number(args.risk)} %", "tokens": shown(args.efficiency),
        "velocity": shown(args.speed), "security": rated(args.security), "value": args.value,
        "legal": rated(args.legal), "architecture": rated(args.architecture), "score": str(total),
        "ux": rated(args.ux), "branch": awareness.shown(args.branch), "history": awareness.shown(args.history),
    }


def parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Score a change and print its block.")
    parser.add_argument("--fix", type=percent, required=True)
    parser.add_argument("--break", dest="risk", type=percent, required=True)
    parser.add_argument("--efficiency", type=cost, required=True)
    parser.add_argument("--speed", type=cost, required=True)
    parser.add_argument("--security", type=estimate, required=True)
    parser.add_argument("--critical", type=count, required=True)
    parser.add_argument("--legal", type=legal, required=True)
    parser.add_argument("--legal-blockers", type=count, required=True)
    parser.add_argument("--architecture", type=architecture, required=True)
    parser.add_argument("--ux", type=estimate)
    parser.add_argument("--branch", type=percent)
    parser.add_argument("--branch-match", type=awareness.branch_match)
    parser.add_argument("--history", type=percent)
    parser.add_argument("--history-match", type=awareness.history_match)
    parser.add_argument("--note", type=note, action="append", default=[])
    layout = parser.add_mutually_exclusive_group()
    layout.add_argument("--commit-table", metavar="REPO")
    layout.add_argument("--message-block", action="store_true")
    layout.add_argument("--pr-table", action="store_true")
    parser.add_argument("--commit", metavar="SHA")
    parser.add_argument("--commits", metavar="BASE..HEAD")
    parser.add_argument("--value", type=worth)
    args = parser.parse_args()
    if args.commit and not args.commit_table:
        parser.error("--commit needs --commit-table")
    if args.commits and not args.pr_table:
        parser.error("--commits needs --pr-table")
    awareness.attach(args, parser)
    keys = [key for key, _ in args.note]
    if len(set(keys)) != len(keys):
        parser.error("--note: at most one note per metric")
    return args


def blocked(args: argparse.Namespace) -> bool:
    return args.critical > 0 or args.legal_blockers > 0


def commit_table(scored: Scored) -> int:
    args, code = scored.args, scored.verdict[2]
    try:
        lead = lead_lines(args.commit_table, args.commit, git)
    except LookupError as error:
        print(f"score: {error}", file=sys.stderr)
        return 4 if code == 4 else 2
    text = block(scored)
    print("\n".join((*lead, text)), flush=True)
    if args.commit:
        committed(args.commit_table, args.commit, values_of(args, scored.total), text)
    return code


def main() -> int:
    args = parse()
    total = score(args)
    try:
        metrics, extras = labels()
    except LABEL_ERRORS as error:
        print(f"score: labels {LABELS}: {error!r}", file=sys.stderr)
        return 4 if blocked(args) else 2
    scored = Scored(args, total, displayed(args, total), metrics, extras, gate(args, metrics, extras))
    if args.commit_table:
        return commit_table(scored)
    if args.pr_table:
        return pr_table(scored)
    text = block(scored)
    print(text, flush=True)
    if args.message_block:
        journal(args, total, text)
    return scored.verdict[2]


def plain(value: float | str) -> float | int | None:
    if not isinstance(value, float):
        return None
    return int(value) if value.is_integer() else value


def values_of(args: argparse.Namespace, total: int) -> dict:
    return {
        "fix": plain(args.fix), "break": plain(args.risk), "tokens": plain(args.efficiency),
        "velocity": plain(args.speed), "security": plain(args.security[0]), "score": total,
    }


def journal(args: argparse.Namespace, total: int, text: str) -> None:
    try:
        path = journal_path()
    except OSError as error:
        print(f"score: journal: {error}", file=sys.stderr)
        return
    try:
        here = Path.cwd()
        branch = git_read(here, "branch", "--show-current") or None
        append(path, [entry(int(time.time()), origin(here), branch, None, (values_of(args, total), text))])
    except (OSError, ValueError) as error:
        print(f"score: journal {path}: {getattr(error, 'strerror', None) or error}", file=sys.stderr)


def committed(repo: str, commit: str, values: dict, text: str) -> None:
    """Args:
        repo: the --commit-table repository.
        commit: the --commit revision.
        values: values_of() the block.
        text: the block the commit carries.

    Returns:
        Appends one row with the full sha and the commit time unless the
        journal holds one for its remote and sha; a failure prints one
        stderr line.
    """
    path = journal_path()
    try:
        sha = git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}")
        place = origin(Path(repo))
        if (place[0], sha) not in known(path):
            when = int(git(repo, "show", "-s", "--format=%ct", sha))
            branch = git_read(Path(repo), "branch", "--show-current") or None
            append(path, [entry(when, place, branch, sha, (values, text))])
    except (OSError, ValueError, LookupError) as error:
        print(f"score: journal {path}: {getattr(error, 'strerror', None) or error}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
