import pytest

from quality.generic import markdown

FILES = {"docs/guide.md", "docs/img/a.png", "docs/img/README.md", "README.md", "src/run.py", "bare/x.txt", "src/pkg/index.rst"}
FOLDERS = {".", "docs", "docs/img", "src", "src/pkg", "bare"}
TREE = (FILES, FOLDERS)
INDEX = ["index.rst", "index.md", "README.md", "README.rst"]


@pytest.mark.parametrize(
    ("text", "folder", "expected"),
    [
        ("[a](guide.md)\n[b](missing.md)\n", "docs", [2]),
        ("[a](../README.md#top)\n[b](/src/run.py)\n[c](/src/gone.py)\n", "docs", [3]),
        ("![i](img/a.png)\n![j](img/b.png)\n", "docs", [2]),
        ("[web](https://example.org/x)\n[mail](mailto:a@b.c)\n[here](#part)\n[proto](//cdn.example/x)\n", "", []),
        ("```\n[a](missing.md)\n```\n[b](missing.md)\n", "", [4]),
        ("[folder](img/)\n[nofolder](../bare)\n[absent](nothing/)\n", "docs", [2, 3]),
        ("[parent](../)\n[dots](./)\n", "docs", []),
        ("[outside](../../x.md)\n", "docs", [1]),
    ],
    ids=["relative", "root-and-anchor", "image", "external", "fenced", "folder-needs-index", "dots-only", "outside"],
)
def test_broken_links(text, folder, expected):
    assert markdown.broken_links(text, folder, TREE, INDEX) == expected


@pytest.mark.parametrize(
    ("text", "folder", "expected"),
    [
        ("see `docs/img/` now\n", "", [1]),
        ("see [`docs/img/`](docs/img/) now\n", "", []),
        ("see `bare/` now\n", "", []),
        ("see `src/run.py` now\n", "", []),
        ("see `/docs/img` and `<a>/b` and `docs/{x}`\n", "", []),
        ("see `img/`\n", "docs", [1]),
        ("``` \n`docs/img/`\n```\n`src/pkg`\n", "", [4]),
        ("`./` and `../` and `/`\n", "docs", []),
    ],
    ids=["folder-with-index", "linked", "folder-without-index", "file", "absolute-and-placeholder", "relative-to-file", "fenced", "path-words"],
)
def test_unlinked_paths(text, folder, expected):
    assert markdown.unlinked_paths(text, folder, TREE, INDEX) == expected
