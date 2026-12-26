import json
from dataclasses import dataclass

from quality import QualityError, printable
from quality.report import EXIT_ERROR

LINE_END = b"\n"


@dataclass(frozen=True, repr=False)
class Answer:
    """
    Args:
        code: The exit code.
        text: What stdout gets, or None for nothing.
        error: The line stderr gets, or None.
        sarif: The content of the --sarif file, or None.
    """

    code: int
    text: str | None
    error: str | None
    sarif: bytes | None

    def encoded(self) -> bytes:
        head = json.dumps([self.code, self.text, self.error, self.sarif is not None]).encode("ascii")
        return head + LINE_END + (b"" if self.sarif is None else self.sarif)


def decoded(data: bytes) -> Answer:
    head, _, rest = data.partition(LINE_END)
    code, text, error, has_sarif = json.loads(head)
    return Answer(code, text, error, rest if has_sarif else None)


def complaint(error: Exception) -> str:
    """
    Args:
        error: What ended a command.

    Returns:
        The line that says so; of an error quality did not foresee only its
        type, since its text may quote a file.
    """
    if isinstance(error, QualityError):
        return f"quality: error: {printable(str(error))}"
    return f"quality: internal error: {type(error).__name__}"


def named(step: dict) -> str:
    """
    Args:
        step: An open step, as Board.rule(), Board.tool() and Shown write it.

    Returns:
        Its words in the message.
    """
    if "rule" in step:
        return f"rule {step['rule']}" if step["file"] is None else f"rule {step['rule']} at {printable(step['file'])}"
    return f"tool {step['tool']}" if step["files"] is None else f"tool {step['tool']} with {step['files']} file(s)"


def stopped(seconds: int, steps: list, as_json: bool) -> Answer:
    """
    Args:
        seconds: The limit the run reached.
        steps: What was open then.
        as_json: Whether --json is given.

    Returns:
        The answer of a run that ended there, without a finding.
    """
    still = ", ".join(named(step) for step in steps) if steps else "no rule and no tool"
    error = f"quality: error: stopped at the limit of {seconds} seconds, so no finding is reported; still open: {still}"
    document = json.dumps({"stopped": {"seconds": seconds, "open": steps}})
    return Answer(EXIT_ERROR, document if as_json else None, error, None)


def lost(signum: int | None) -> Answer:
    """
    Args:
        signum: The signal that ended the process of the check, or None.

    Returns:
        The answer of a run that never gave one.
    """
    reason = "" if signum is None else f": signal {signum} ended it"
    return Answer(EXIT_ERROR, None, f"quality: error: the check ended without an answer{reason}", None)
