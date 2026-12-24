import contextlib

import yaml

from quality import QualityError
from quality.declared.reader import FILE_BYTES, loaded, read
from quality.repo import IGNORE_FILE

FOLDER = ".quality/"


def content(snapshot, path: str) -> bytes | None:
    """
    Args:
        snapshot: Snapshot of one side.
        path: A repository settings file such as `.quality/legal.yml`.

    Returns:
        What it holds, or None when the side holds no such file.

    Raises:
        QualityError: The file is a link or over the size limit.
    """
    if path in snapshot.irregular or path in snapshot.unchecked:
        raise QualityError(f"{path} must be a regular file under the size limit")
    return snapshot.data(path) if path in snapshot.files else None


def refuse_unfit(snapshot) -> None:
    """
    Args:
        snapshot: The checked side, before a tool reads a file of it.

    Raises:
        QualityError: A settings file is over the size limit or breaks a
            bound of reader.read(), or those below FOLDER hold more than
            FILE_BYTES together. One that is wrong in another way is left to
            its own reader, which knows its message.
    """
    together = 0
    for path in sorted({*snapshot.files, *snapshot.unchecked}.difference(snapshot.irregular)):
        if path == IGNORE_FILE or (path.startswith(FOLDER) and path.endswith(".yml")):
            data = content(snapshot, path)
            together += 0 if path == IGNORE_FILE else len(data)
            if len(data) <= FILE_BYTES < together:
                raise QualityError(f"the .yml files below {FOLDER} hold more than {FILE_BYTES} bytes together, the most they may hold")
            judge(data, path)


def judge(data: bytes, path: str) -> None:
    """
    Args:
        data: Content of a settings file.
        path: Its path, for the error.

    Raises:
        QualityError: See reader.read(). The slow reader judges only what
            libyaml refuses.
    """
    for repeats in (False, True):
        with contextlib.suppress(yaml.YAMLError):
            read(data, path, repeats, lambda _loader, _root: None)
            return


def document(snapshot, path: str) -> dict | None:
    """
    Args:
        snapshot: Snapshot of one side.
        path: A repository settings file such as `.quality/legal.yml`.

    Returns:
        Its YAML mapping, an empty file as an empty one, or None when the
        side holds no such file.

    Raises:
        QualityError: See content() and mapping_of().
    """
    data = content(snapshot, path)
    return None if data is None else mapping_of(data, path)


def mapping_of(data: bytes, path: str) -> dict:
    """
    Args:
        data: Content of a repository settings file.
        path: Its path, for the error.

    Returns:
        Its YAML mapping, an empty file as an empty one.

    Raises:
        QualityError: It is no valid YAML, repeats a key of one mapping,
            holds no mapping, or see reader.read().
    """
    try:
        found = loaded(data, path, repeats=False)
    except yaml.constructor.ConstructorError as error:
        message = f"{path}: {error.problem}"
        raise QualityError(message) from None
    except yaml.YAMLError:
        message = f"{path} is not valid YAML"
        raise QualityError(message) from None
    found = {} if found is None else found
    if not isinstance(found, dict):
        raise QualityError(f"{path} must be a mapping")
    return found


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
