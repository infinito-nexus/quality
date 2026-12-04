from quality.adapters.pymodules import Index


class Files:
    """
    Args:
        files: Repository path to the text of the file.
    """

    def __init__(self, files: dict):
        self.files = files

    def text(self, path: str) -> bytes:
        return self.files[path].encode()


def flagged_by(kind, path: str, files: dict) -> list:
    """
    Args:
        kind: Tests or a subclass that judges a test module.
        path: The test module to judge.
        files: Repository path to the text of the file, the module included.

    Returns:
        The def line of each test that kind flags.
    """
    return kind(Index(Files(files))).flagged(path)


def def_lines(text: str) -> list:
    """
    Args:
        text: A test module.

    Returns:
        The line of each test function's def.
    """
    return [index for index, line in enumerate(text.splitlines(), start=1) if line.lstrip().startswith("def test_")]
