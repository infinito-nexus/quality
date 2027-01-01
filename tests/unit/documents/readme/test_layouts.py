import pytest

from quality.generic.documents.readme import BUILTINS
from tests.unit.documents.readme.support import FILES, LAYOUTS, PAGE
from tests.unit.documents.support import judged, side_of


@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_complete_readme_passes_every_rule(tmp_path, layout):
    side = side_of(tmp_path, {**FILES, PAGE: LAYOUTS[layout]})
    assert [(name, found) for name in BUILTINS for found in judged(f"convention.{name}", side)] == []


def test_an_empty_readme_lacks_everything_and_breaks_no_rule(tmp_path):
    side = side_of(tmp_path, {**FILES, PAGE: ""})
    reported = {name for name in BUILTINS if judged(f"convention.{name}", side)}
    assert reported == {"readme-picture", "readme-sentence", "readme-diagram", "readme-section-missing", "readme-list", "readme-badge-missing"}


def test_only_the_readme_at_the_root_is_judged(tmp_path):
    side = side_of(tmp_path, {**{path: text for path, text in FILES.items() if path != PAGE}, f"roles/web/{PAGE}": "web\n"})
    assert [name for name in BUILTINS if judged(f"convention.{name}", side)] == []
