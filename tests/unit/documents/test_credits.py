import pytest

from quality.generic.documents.credits import (
    credits_of,
    same_place,
    usual_addresses,
)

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
        (f"## Credits\n[**Ada Lovelace**]({ADA}/ \"Site\")\n", [(2, "Ada Lovelace", ADA)]),
        (f"## Credits\n[**Ada Lovelace**][ada]\n\n[ada]: {ADA}\n", []),
        (f"## Credits\nIcons ([MIT License]({ADA}/mit), [Source Code]({ADA}/a), [Creative Commons]({ADA}/by))\n", []),
    ],
    ids=["linked", "bold", "bare", "bare-and-linked", "next-section", "elsewhere", "code", "local-link", "title", "reference", "things"],
)
def test_the_people_of_a_credits_section(text, expected):
    assert credits_of(text) == expected


@pytest.mark.parametrize(("addresses", "usual"), [([ADA, ADA, "https://other.example.org"], ADA), ([ADA, "https://other.example.org"], None), ([None], None)], ids=["most", "tie", "no-link"])
def test_the_usual_address_is_that_of_more_than_half_the_credits(addresses, usual):
    found = usual_addresses([(1, "Ada Lovelace", address) for address in addresses])
    assert found == ({} if usual is None else {"Ada Lovelace": usual})


@pytest.mark.parametrize(("address", "same"), [(ADA, True), (f"{ADA}/about", True), (f"{ADA}.uk", False), (None, False)])
def test_a_page_below_an_address_is_the_same_place(address, same):
    assert same_place(address, ADA) is same
