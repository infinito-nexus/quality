import pytest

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


@pytest.mark.parametrize("builtin", sorted(RULES))
def test_a_pin_rule_scans_only_the_files_of_the_run(tmp_path, monkeypatch, builtin):
    rule, line = RULES[builtin]
    scans = called_with(monkeypatch, pins, "dockerfile_pins")
    keyed = called_with(monkeypatch, pins, "keyed_pins")
    hits = BUILTINS[builtin](bound_of(rule, "builtin", {"app/Dockerfile": "dockerfile"}), snapshot_of(tmp_path, FILES))
    assert [(hit.path, hit.line) for hit in hits] == [("app/Dockerfile", line)]
    assert [scanned.path for scanned in scans] == ["app/Dockerfile"]
    assert not keyed


@pytest.mark.parametrize("builtin", sorted(RULES))
def test_a_clean_file_of_the_run_gets_no_finding_of_another(tmp_path, builtin):
    rule, _line = RULES[builtin]
    snapshot = snapshot_of(tmp_path, FILES)
    assert BUILTINS[builtin](bound_of(rule, "builtin", {"clean/Dockerfile": "dockerfile"}), snapshot) == []
