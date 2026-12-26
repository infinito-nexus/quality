import pytest

from tests.skills.review.support import module

judgement = module("judgement")

KEYWORDS = ("close", "closes", "closed", "fix", "fixes", "fixed", "resolve", "resolves", "resolved")
DOCUMENTED = ("{} #10", "{}: #10", "{} octo-org/octo-repo#100")
CLOSING = [form.format(word) for word in KEYWORDS for form in DOCUMENTED]
CLOSING += ["CLOSES #10", "CLOSES: #10", "Resolves #10, resolves #123, resolves octo-org/octo-repo#100"]
CLOSING += ["Closes:#10", "FIXED:#1", "fix **#1**", "Fixes: *#1*", "resolve ***#1***"]
HARMLESS = [
    "See #10",
    "Fixes 10",
    "Fixing #10 is left to the reader",
    "The prefix #10 stands before the name",
    "Closes the #10 menu",
    "Closes - #10",
    "Closes: the menu",
    "Fix ** #10",
    "The label keeps a fixed:#3a3a3a grey",
    "Nothing closes. #10 stays open",
]


@pytest.mark.parametrize("text", CLOSING)
def test_a_message_that_closes_an_issue_once_posted_is_refused(text: str):
    assert "issue to close" in judgement.message_fault(f"The dialog {text} of the page")


@pytest.mark.parametrize("text", HARMLESS)
def test_a_message_that_closes_nothing_is_taken(text: str):
    assert judgement.message_fault(text) is None
