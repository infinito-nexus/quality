import pathlib


def merge(first: pathlib.Path, second: pathlib.Path) -> str:
    with first.open() as left:
        with second.open() as right:
            return left.read() + right.read()


def name_of(path: pathlib.Path) -> str:
    return path.name
