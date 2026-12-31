from tests.integration.support import report
from tests.unit.documents.readme.support import FILES

WORKFLOW = ".github/workflows/quality.yml"
CALL = "name: Quality\non:\n  pull_request:\njobs:\n  quality:\n    uses: infinito-nexus/quality/.github/workflows/check.yml@{} # {}\n"
OLD, NEW = "v1.10.2", "v2.0.0"


def pin(target, version: str) -> None:
    """
    Args:
        target: The fixture repository.
        version: The release of quality its workflow calls from now on, by
            the commit and the comment behind it.
    """
    target.write(WORKFLOW, CALL.format(version[-1] * 40, version))


def settle(target, files: dict, version: str | None = None) -> None:
    """
    Args:
        target: The fixture repository.
        files: Files it gets, path to text, beside those of a complete one.
        version: As for pin(), None for no workflow that calls quality.
    """
    for path, text in {**FILES, **files}.items():
        target.write(path, text)
    if version is not None:
        pin(target, version)


def found(result, prefix: str) -> list:
    """
    Args:
        result: A check with `--json`.
        prefix: Start of the wanted rule ids.

    Returns:
        (rule without the prefix, path, line, value) per finding, sorted.
    """
    hits = (finding for finding in report(result)["findings"] if finding["rule"].startswith(prefix))
    return sorted(((hit["rule"].removeprefix(prefix), hit["path"], hit["line"], hit["value"]) for hit in hits), key=str)
