from pathlib import Path

import pytest

from tests.integration.support import findings_of_rule

RULE = "test.value-pinning"
SOURCE = "src/caps.rs"
PROGRAMS = Path(__file__).resolve().parent / "rust_pins"
PINNED = (10, 20, 27, 32, 39, 46, 53, 63, 70, 77, 84, 90, 97, 102)


@pytest.fixture
def reported(target):
    def run(name: str) -> list:
        target.write(SOURCE, (PROGRAMS / name).read_text(encoding="utf-8"))
        target.commit()
        return findings_of_rule(target.check("--all", "--json", "--rule", RULE), RULE)

    return run


def test_every_test_that_writes_down_values_of_a_repository_file_is_reported(reported):
    assert reported("pinned.txt") == [(SOURCE, line) for line in PINNED]


def test_synthetic_input_and_invariants_are_not_reported(reported):
    assert reported("allowed.txt") == []
