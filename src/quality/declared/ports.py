from quality import QualityError
from quality.declared import document, known_keys

PATH = ".quality/ports.yml"
SOURCES = "sources"


def port_sources(snapshot) -> list:
    """
    Args:
        snapshot: Snapshot of one side.

    Returns:
        The gitignore-style patterns `sources` of .quality/ports.yml lists,
        the files that define the repository's ports, such as
        `meta/services.yml`; empty without the file.

    Raises:
        QualityError: The file holds another key, or `sources` is missing or
            no non-empty list of non-empty strings.
    """
    declared = document(snapshot, PATH)
    if declared is None:
        return []
    known_keys(declared, (SOURCES,), PATH)
    patterns = declared.get(SOURCES)
    if not isinstance(patterns, list) or not patterns or not all(isinstance(item, str) and item for item in patterns):
        raise QualityError(f"{PATH}: {SOURCES} must be a non-empty list of globs")
    return patterns
