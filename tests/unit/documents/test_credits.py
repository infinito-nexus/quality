import pytest

from quality.generic.documents.credits import credits_of

ADA = "https://ada.example.org"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"## Credits\n\nBy [Ada Lovelace]({ADA}).\n", [(3, "Ada Lovelace", ADA)]),
        (f"### credits\nBy **[Ada Lovelace]({ADA})** and [**Alan Turing**]({ADA}/t)\n", [(2, "Ada Lovelace", ADA), (2, "Alan Turing", f"{ADA}/t")]),
        ("## Credits\nBy **Ada Lovelace** for **Infinito.Nexus Project** and **core**\n", [(2, "Ada Lovelace", None)]),
        (f"## Credits\n**Ada Lovelace**, see [Ada Lovelace]({ADA})\n", [(2, "Ada Lovelace", ADA)]),
        ("## Credits\n\n## Use\n**Ada Lovelace**\n", []),
        ("Thanks to **Ada Lovelace**\n", []),
        ("## Credits\n```\n**Ada Lovelace**\n```\n", []),
        ("## Credits\n[Ada Lovelace](people/ada.md)\n", []),
    ],
    ids=["linked", "bold", "bare", "bare-and-linked", "next-section", "elsewhere", "code", "local-link"],
)
def test_the_people_of_a_credits_section(text, expected):
    assert credits_of(text) == expected
