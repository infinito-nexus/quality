from pathlib import Path

FIXTURES = Path(__file__).parents[1] / "fixtures" / "source"


class Tree:
    """
    Args:
        files: Repository path to the text of the file.
        links: The paths among them that are symlinks.
    """

    def __init__(self, files: dict, links: set):
        self.files = files
        self.links = links

    def data(self, path: str) -> bytes:
        return self.files[path].encode()
