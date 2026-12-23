import yaml

from quality import QualityError
from quality.uniqueyaml import load_unique


def document(snapshot, path: str) -> dict | None:
    """
    Args:
        snapshot: Snapshot of one side.
        path: A repository settings file such as `.quality/legal.yml`.

    Returns:
        Its YAML mapping, an empty file as an empty one, or None when the
        side holds no such file.

    Raises:
        QualityError: The file is a link or over the size limit, or as
            mapping_of() says.
    """
    if path in snapshot.irregular or path in snapshot.unchecked:
        raise QualityError(f"{path} must be a regular file under the size limit")
    return mapping_of(snapshot.data(path), path) if path in snapshot.files else None


def mapping_of(data: bytes, path: str) -> dict:
    """
    Args:
        data: Content of a repository settings file.
        path: Its path, for the error.

    Returns:
        Its YAML mapping, an empty file as an empty one.

    Raises:
        QualityError: It is no valid YAML, repeats a key of one mapping, or
            holds no mapping.
    """
    try:
        loaded = load_unique(data)
    except yaml.constructor.ConstructorError as error:
        message = f"{path}: {error.problem}"
        raise QualityError(message) from None
    except yaml.YAMLError:
        message = f"{path} is not valid YAML"
        raise QualityError(message) from None
    loaded = {} if loaded is None else loaded
    if not isinstance(loaded, dict):
        raise QualityError(f"{path} must be a mapping")
    return loaded


def known_keys(mapping: dict, keys: tuple, where: str) -> None:
    """
    Args:
        mapping: A mapping read from a settings file.
        keys: The keys it may hold.
        where: Its file and place, for the error.

    Raises:
        QualityError: It holds another key.
    """
    unknown = sorted(str(key) for key in mapping if key not in keys)
    if unknown:
        raise QualityError(f"{where} has unknown keys {unknown}, expected {', '.join(keys)}")
