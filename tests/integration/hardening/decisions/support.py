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


def judged(target: Target, mode: str, before: dict, after: dict) -> dict:
    """
    Args:
        target: Empty repository.
        mode: `staged` or `base`.
        before: Files of the old side, as apply() reads them.
        after: What the change does to them, as apply() reads them.

    Returns:
        The JSON report of that mode on the change.
    """
    target.write("seed.py", "x = 1\n")
    apply(target, before)
    target.start_feature(mode)
    apply(target, after)
    target.advance(mode)
    return report(target.judge(mode, "--json"))


def places(document: dict, rule: str) -> list:
    """
    Args:
        document: A JSON report.
        rule: A rule id.

    Returns:
        Path and line of each finding of that rule, in report order.
    """
    return [(item["path"], item["line"]) for item in document["findings"] if item["rule"] == rule]
