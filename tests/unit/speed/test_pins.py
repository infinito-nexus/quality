import pytest

from quality import QualityError
from quality.declared import pins
from quality.version.pinrules import BUILTINS
from tests.unit.deep.support import bound_of, snapshot_of
from tests.unit.speed.support import called_with

UNTAGGED = "FROM debian\n"
WATCHED = "FROM debian:13\n"
WAIVER_AT_NOTHING = "# held: a reason\nENV A=1\n"
FILES = {
    ".github/dependabot.yml": "version: 2\nupdates:\n  - package-ecosystem: docker\n    directory: /clean\n    schedule: {interval: weekly}\n",
    ".quality/pins.yml": "sources:\n  - files: [versions.yml]\n    image: image\n    version: version\nwaiver: 'held:'\n",
    "app/Dockerfile": UNTAGGED + WAIVER_AT_NOTHING,
    "other/Dockerfile": UNTAGGED + WAIVER_AT_NOTHING,
    "clean/Dockerfile": WATCHED,
    "compose.yml": "services:\n  app:\n    image: nginx\n",
}
RULES = {
    "image-pin-class": ("version.image-pin-class", 1),
    "unwatched-pin": ("version.unwatched-pin", 1),
    "waiver-placement": ("version.waiver-placement", 2),
}


def findings(builtin: str, path: str, snapshot) -> list:
    rule, _line = RULES[builtin]
    return [(hit.path, hit.line) for hit in BUILTINS[builtin](bound_of(rule, "builtin", {path: "dockerfile"}), snapshot)]


def test_the_pin_rules_scan_each_file_once_together(tmp_path, monkeypatch):
    scans = called_with(monkeypatch, pins, "dockerfile_pins")
    snapshot = snapshot_of(tmp_path, FILES)
    for builtin, (_rule, line) in RULES.items():
        assert findings(builtin, "app/Dockerfile", snapshot) == [("app/Dockerfile", line)]
        assert findings(builtin, "clean/Dockerfile", snapshot) == []
    assert sorted(scanned.path for scanned in scans) == ["app/Dockerfile", "clean/Dockerfile", "other/Dockerfile"]


def test_a_file_outside_the_run_that_nests_too_deep_stops_the_check(tmp_path):
    deep = "services:\n  app:\n    image: nginx\nx: " + "[" * 2000 + "]" * 2000 + "\n"
    snapshot = snapshot_of(tmp_path, {**FILES, "compose.yml": deep})
    for builtin in RULES:
        with pytest.raises(QualityError, match="compose.yml nests too deep to parse"):
            findings(builtin, "clean/Dockerfile", snapshot)
