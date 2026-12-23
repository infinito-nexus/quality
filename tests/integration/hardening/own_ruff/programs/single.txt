import pathlib


def merge(first: pathlib.Path, second: pathlib.Path) -> str:
    with first.open() as left:
        return left.read() + second.name
