from quality import QualityError
from quality.declared import document, known_keys, mapping_of
from quality.limit.board import DEFAULT_SECONDS

PATH = ".quality/limits.yml"
CHECK_SECONDS = "check_seconds"
MOST_SECONDS = 3000


def check_seconds(declared: dict | None) -> int:
    """
    Args:
        declared: Content of .quality/limits.yml, or None without it.

    Returns:
        The seconds a check may take.

    Raises:
        QualityError: The file holds another key, or `check_seconds` is no
            whole number from DEFAULT_SECONDS to MOST_SECONDS.
    """
    if not declared:
        return DEFAULT_SECONDS
    known_keys(declared, (CHECK_SECONDS,), PATH)
    seconds = declared[CHECK_SECONDS]
    if type(seconds) is not int or not DEFAULT_SECONDS <= seconds <= MOST_SECONDS:
        raise QualityError(f"{PATH}: {CHECK_SECONDS} must be a whole number from {DEFAULT_SECONDS} to {MOST_SECONDS}")
    return seconds


def ruling_seconds(snapshot, base: str | None, most: int) -> int:
    """
    Args:
        snapshot: The checked side.
        base: The commit whose file rules the run, or None for the checked
            side's own.
        most: Size over which that commit's file counts as absent, as a
            faulty one does.

    Returns:
        The seconds the run may take.

    Raises:
        QualityError: The checked side's file is faulty, whichever rules.
    """
    own = check_seconds(document(snapshot, PATH))
    if base is None:
        return own
    try:
        blob = snapshot.repo.blob_at(base, PATH, most)
        return check_seconds(None if blob is None else mapping_of(blob, PATH))
    except QualityError:
        return DEFAULT_SECONDS
