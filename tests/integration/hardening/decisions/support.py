from quality.online.outcome import NOT_ASKED
from tests.integration.support import Target, report


def apply(target: Target, files: dict) -> None:
    """
    Args:
        target: Repository whose work tree changes.
        files: Path to the new content, or to None for a file to delete.
    """
    for path, text in files.items():
        if text is None:
            (target.path / path).unlink()
        else:
            target.write(path, text)


def entry(rule: str, *paths: str) -> str:
    """
    Args:
        rule: A rule id or a group.
        paths: Where the entry waives it, or nothing for everywhere.

    Returns:
        One entry of the ignore file.
    """
    listed = f"  paths: [{', '.join(paths)}]\n" if paths else ""
    return f"- rule: {rule}\n{listed}  reason: fixture\n"


def judged(target: Target, mode: str, before: dict, after: dict, *flags: str) -> dict:
    """
    Args:
        target: Empty repository.
        mode: `staged` or `base`.
        before: Files of the old side, as apply() reads them.
        after: What the change does to them, as apply() reads them.
        flags: Further options of the check.

    Returns:
        The JSON report of that mode on the change.
    """
    target.write("seed.py", "x = 1\n")
    apply(target, before)
    target.start_feature(mode)
    apply(target, after)
    target.advance(mode)
    return report(target.judge(mode, "--json", *flags))


def offline_notes(document: dict) -> list:
    """
    Args:
        document: A JSON report.

    Returns:
        Its notes without those on the rules that wait for --online.
    """
    return [note for note in document["notes"] if not note.endswith(NOT_ASKED)]


def places(document: dict, rule: str) -> list:
    """
    Args:
        document: A JSON report.
        rule: A rule id.

    Returns:
        Path and line of each finding of that rule, in report order.
    """
    return [(item["path"], item["line"]) for item in document["findings"] if item["rule"] == rule]
