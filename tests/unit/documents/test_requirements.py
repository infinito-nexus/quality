import pytest

from quality.generic.documents.requirements import stateless

HEAD = "# 001 - A\n\n## Acceptance Criteria\n\n"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (HEAD + "- [ ] Open.\n- [x] Done.\n", []),
        (HEAD + "### Part\n\n* [X] Done.\n  - Evidence: a test\n- Moved to 002.\n", []),
        (HEAD + "- [ ] Open.\n- [] Unknown.\n- [-] Unknown.\n-[x] Unknown.\n  - [✓] Unknown.\n- [x ] Unknown.\n", [6, 7, 8, 9, 10]),
        (HEAD + "- [x](a.md) is a link\n- [x] Done.\n- [x]: b.md\n- [1] a note\n", []),
        (HEAD + "1. [x] Done.\n2) [ ] Open.\n3. [] Unknown.\n", [7]),
        (HEAD + "- Criterion one.\n", [None]),
        (HEAD + "```\n- [ ] Sample.\n```\n", [None]),
        ("# 001 - A\n\n- [ ] Open.\n", [None]),
        (HEAD + "- [x] Done.\n\n## Notes\n\n- [] A note.\n", []),
        ("# 001 - A\n\n## acceptance criteria (draft)\n- [ ] Open.\n", []),
        ("", [None]),
    ],
    ids=["boxes", "nested-and-notes", "unknown-boxes", "links", "numbered", "no-box", "box-in-code", "no-section", "other-section", "heading-case", "empty"],
)
def test_a_requirement_shows_the_state_of_its_criteria(text, expected):
    assert stateless(text) == expected
