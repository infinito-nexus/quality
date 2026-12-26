from types import SimpleNamespace

import pytest

from quality import QualityError
from quality.declared.pins import discover
from quality.snapshot import Snapshot
from quality.version import pinrules
from quality.version.pinrules import BUILTINS
from tests.unit.deep.support import DATA, bound_of, snapshot_of
from tests.unit.speed.support import called_with

DOCKERFILE = "FROM debian\n"
DEEP = "services:\n  app:\n    image: nginx\nx: " + "[" * 2000 + "]" * 2000 + "\n"


class Blobs:
    """
    Args:
        files: Path to the text of its blob.

    Attributes:
        requests: The files of each export, one entry per git process.
    """

    def __init__(self, files: dict):
        self.files = files
        self.requests = []

    def export_blobs(self, targets: dict, _request) -> None:
        self.requests.append(sorted(targets))
        for path, places in targets.items():
            for place in places:
                place.write_text(self.files[path], encoding="utf-8")


def found_and_requests(root, count: int) -> tuple:
    """
    Args:
        root: Folder of the snapshot.
        count: How many services the repository holds.

    Returns:
        How many pins discover() finds and how many exports it takes, no
        file being on disk before.
    """
    files = {}
    for index in range(count):
        files |= {f"app{index}/Dockerfile": DOCKERFILE, f"app{index}/LICENSE": "none\n", f"app{index}/compose.yml": "services: {}\n"}
    root.mkdir()
    blobs = Blobs(files)
    pending = {path: SimpleNamespace(oid=path) for path in files}
    snapshot = Snapshot(root, dict.fromkeys(files), [], set(), DATA.kinds, set(), {}, blobs, pending)
    return len(discover(snapshot, snapshot.paths())), len(blobs.requests)


def test_more_files_take_no_more_exports(tmp_path):
    pins, exports = found_and_requests(tmp_path / "small", 2)
    assert (pins, exports < 6) == (2, True)
    assert found_and_requests(tmp_path / "large", 20) == (20, exports)


@pytest.mark.parametrize(("compose", "stops"), [(DEEP, True), ("services: {}\n", False)], ids=["too-deep", "flat"])
def test_a_file_outside_the_run_that_nests_too_deep_stops_the_check(tmp_path, compose, stops):
    snapshot = snapshot_of(tmp_path, {"app/Dockerfile": DOCKERFILE, "compose.yml": compose})
    bound = bound_of("version.image-pin-class", "builtin", {"app/Dockerfile": "dockerfile"})
    if stops:
        with pytest.raises(QualityError, match="compose.yml is too large to parse: nests more"):
            BUILTINS["image-pin-class"](bound, snapshot)
    else:
        assert [(hit.path, hit.line) for hit in BUILTINS["image-pin-class"](bound, snapshot)] == [("app/Dockerfile", 1)]


BUILT = "services:\n  a: {{build: ., image: '{built}'}}\n  b: {{image: '{pulled}'}}\n"


@pytest.mark.parametrize(
    ("built", "pulled", "expected"),
    [
        ("app:1.2", "app:latest", [3]),
        ("app:nightly", "app:nightly", []),
        ("app:nightly", "app:nightly@sha256:0123abcd", [3]),
        ("app", "app:latest", []),
        ("app:latest", "app", []),
        ("app:1.2", "app", [3]),
    ],
)
def test_only_the_image_a_service_builds_goes_without_a_version(tmp_path, built, pulled, expected):
    snapshot = snapshot_of(tmp_path, {"compose.yml": BUILT.format(built=built, pulled=pulled)})
    hits = BUILTINS["image-pin-class"](bound_of("version.image-pin-class", "builtin", {"compose.yml": "compose"}), snapshot)
    assert [hit.line for hit in hits] == expected


def test_a_tag_a_build_names_goes_without_a_version(tmp_path):
    built = "services:\n  a: {build: {context: ., tags: ['app:dev']}, image: 'app:1.2'}\n"
    snapshot = snapshot_of(tmp_path, {"compose.yml": f"{built}  b: {{image: 'app:dev'}}\n  c: {{image: 'app:nightly'}}\n"})
    hits = BUILTINS["image-pin-class"](bound_of("version.image-pin-class", "builtin", {"compose.yml": "compose"}), snapshot)
    assert [hit.line for hit in hits] == [4]


def test_a_compose_file_is_read_once_for_all_its_images(tmp_path, monkeypatch):
    snapshot = snapshot_of(tmp_path, {"compose.yml": "services:\n  a: {build: ., image: own}\n  b: {image: nginx}\n  c: {image: redis}\n"})
    calls = called_with(monkeypatch, pinrules, "built_images")
    hits = BUILTINS["image-pin-class"](bound_of("version.image-pin-class", "builtin", {"compose.yml": "compose"}), snapshot)
    assert ([hit.line for hit in hits], len(calls)) == ([3, 4], 1)


@pytest.mark.parametrize("start", ["", "\ufeff"], ids=["plain", "byte-order-mark"])
@pytest.mark.parametrize("behind", ["", "\t"], ids=["bare", "tab"])
def test_an_image_jinja_ends_is_no_pin(tmp_path, start, behind):
    text = f"{start}services:\n  a:{behind}\n    image: nginx:1{{{{ patch }}}}\n  b:\n    image: redis:8\n"
    snapshot = snapshot_of(tmp_path, {"compose.yml.j2": text})
    assert [(pin.name, pin.version, pin.line) for pin in discover(snapshot, snapshot.paths())] == [("redis", "8", 5)]
