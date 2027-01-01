import html
import json
import re
from pathlib import Path

from quality import QualityError
from quality.agent.ledger import lf_lines

from .target import Change, blob_text, target_blobs

UX = "ux"
KEYS = ("rule", "severity", "path", "line", "message")
WEIGHTS = {"high": 25, "medium": 10, "low": 5}
MESSAGE_LENGTH = 300
BLANKS = {0xA0: " ", 0xAD: " "}
NUMBER = r"\d+(?![0-9A-Za-z])"
CLOSES = rf"(?i:(?<![0-9A-Za-z])(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)(?::\s*|\s+)[*_]*(?:#|GH-){NUMBER})"
LIVE = re.compile(rf"\][(:]|<[A-Za-z/!?]|@\w|://|www\.|\\[^\w\s]|\w#{NUMBER}|{CLOSES}")
PRINCIPLES = (
    "nielsen.visible-status",
    "nielsen.familiar-words",
    "nielsen.user-control",
    "nielsen.consistency",
    "nielsen.error-prevention",
    "nielsen.recognition",
    "nielsen.shortcuts",
    "nielsen.minimal-design",
    "nielsen.error-recovery",
    "nielsen.help",
    "owner.symbol-not-word",
    "owner.tooltip-explains",
    "owner.one-control-height",
    "owner.little-text",
    "owner.next-step",
    "owner.one-question",
    "owner.words-explained",
)
FIXED = {"owner.next-step": "high", "owner.one-question": "low", "owner.words-explained": "low"}


def without_repeat(pairs: list) -> dict:
    """
    Args:
        pairs: The (key, value) pairs of one JSON object.

    Raises:
        ValueError: A key stands in it twice, so its value is a guess.
    """
    if len(dict(pairs)) != len(pairs):
        raise ValueError("repeated key")
    return dict(pairs)


def answer_of(source: str) -> list:
    """
    Args:
        source: The file holding the answer of the judging agent.

    Returns:
        Its findings, unchecked.

    Raises:
        QualityError: The file is unreadable, holds no JSON list or an
            object with a repeated key.
    """
    try:
        answer = json.loads(Path(source).read_text(encoding="utf-8"), object_pairs_hook=without_repeat)
    except (OSError, ValueError, RecursionError) as error:
        raise QualityError(f"{source} holds no readable JSON ({error}); write a list of findings to it") from None
    if not isinstance(answer, list):
        raise QualityError(f"{source} must hold a JSON list of findings, [] for none")
    return answer


def fault_of(item, scope: frozenset) -> str | None:
    """
    Args:
        item: One finding of the answer.
        scope: The reviewed files inside the scope of ux.md.

    Returns:
        Why the finding is refused and what it must be instead, its line
        left to line_fault(), or None.
    """
    if not isinstance(item, dict) or set(item) != set(KEYS):
        return f"must be an object with exactly the keys {', '.join(KEYS)}"
    if item["rule"] not in PRINCIPLES:
        return f"rule must be one of {', '.join(PRINCIPLES)}"
    if not isinstance(item["severity"], str) or item["severity"] not in WEIGHTS:
        return f"severity must be one of {', '.join(WEIGHTS)}"
    if item["rule"] in FIXED and item["severity"] != FIXED[item["rule"]]:
        return f"severity of {item['rule']} must be {FIXED[item['rule']]}"
    if not isinstance(item["path"], str) or item["path"] not in scope:
        return "path must be a file this change touches inside the scope of ux.md"
    return message_fault(item["message"])


def message_fault(message) -> str | None:
    """
    Args:
        message: What the finding says. Somebody may post it as Markdown.

    Returns:
        Why it is refused and what it must be instead, or None.
    """
    fits = isinstance(message, str) and len(message) <= MESSAGE_LENGTH
    shown = html.unescape(message).translate(BLANKS) if fits else ""
    if not shown.strip() or not shown.isprintable():
        return f"message must be one printable line of at most {MESSAGE_LENGTH} characters"
    if LIVE.search(shown):
        return "message must hold no link, tag, @name, escaped sign or issue to close; write 'the img tag' or 'the media rule'"
    return None


def line_fault(line, count: int) -> str | None:
    if not count:
        return "the file has no line after the change; name the file a person sees instead"
    if type(line) is not int or not 1 <= line <= count:
        return f"line must be a line of the file, 1 to {count}"
    return None


def read(source: str | None, change: Change, scope: frozenset) -> list:
    """
    Args:
        source: The file holding the answer of the judging agent, or None.
        change: The reviewed change.
        scope: The reviewed files inside the scope of ux.md.

    Returns:
        A review finding of the lens ux per finding of the answer.

    Raises:
        QualityError: The answer is unreadable, or a finding of it has a
            missing or unknown key, names a rule, a severity, a file or a
            line that does not exist, or repeats an earlier one. Nothing of
            the answer is taken then.
    """
    if source is None:
        return []
    answer = answer_of(source)
    refuse(fault_of(item, scope) for item in answer)
    blobs = {path: oid for (path, _commit), oid in target_blobs(change, {item["path"] for item in answer}).items()}
    counts = {path: len(lf_lines(blob_text(change.repo, oid))) for path, oid in blobs.items()}
    refuse(line_fault(item["line"], counts.get(item["path"], 0)) for item in answer)  # nocheck: clean.default-value -- a deleted file has no line
    refuse(repeats(answer))
    return [{**item, "lens": UX, "commit": None, "tier": None, "blob": blobs[item["path"]]} for item in answer]


def repeats(answer: list):
    """
    Args:
        answer: Findings with every key.

    Yields:
        Per finding why it is refused, when an earlier one names the same
        rule on the same line, or None.
    """
    seen = set()
    for item in answer:
        place = (item["rule"], item["path"], item["line"])
        yield "repeats an earlier finding; name each rule once per line" if place in seen else None
        seen.add(place)


def refuse(faults) -> None:
    for number, fault in enumerate(faults, start=1):
        if fault is not None:
            raise QualityError(f"finding {number}: {fault}")


def value_of(measured: int, judged: list) -> int | str:
    """
    Args:
        measured: The value of the rule findings.
        judged: The findings of the answer.

    Returns:
        The value less the weight of each judged finding, at least 0, as
        `~<n>` when there is one.
    """
    if not judged:
        return measured
    return f"~{max(0, measured - sum(WEIGHTS[item['severity']] for item in judged))}"
