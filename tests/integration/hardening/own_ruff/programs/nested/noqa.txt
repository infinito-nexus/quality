import pathlib


def merge(first: pathlib.Path, second: pathlib.Path) -> str:
    with first.open() as left:  # noqa: SIM117
        with second.open() as right:
            return left.read() + right.read()
