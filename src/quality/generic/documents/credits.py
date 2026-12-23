import re
from collections import Counter

from quality.gate import code_hit
from quality.generic.markdown import prose_lines

SUFFIX = ".md"
SECTION = re.compile(r"##+[ \t]+credits[ \t]*$", re.IGNORECASE)
HEADING = re.compile(r"##+[ \t]")
LINKED = re.compile(r"""\[([^\[\]]+)\]\((https?://[^()\[\]\s]+)(?:[ \t]+(?:"[^"]*"|'[^']*'))?\)""")
BARE = re.compile(r"(?<!\])\*\*([^*\[\]]+)\*\*(?![(\]])")
PERSON = re.compile(r"[A-Z][\w'-]*(?:\s+[A-Z][\w'-]*)+")
THING = re.compile(r"\b(?:Licen[cs]e|Source|Code|Project|Website|Repository|Documentation|Team|Commons)\b")


def people(line: str) -> list:
    """
    Args:
        line: One line of a section "Credits".

    Returns:
        (name, address) of each person it names, the address None for a name
        in bold that no link of the line carries.
    """
    linked = [(name.strip(" *_"), address.rstrip("/")) for name, address in LINKED.findall(line)]
    known = {name for name, _ in linked}
    bare = [(name, None) for name in map(str.strip, BARE.findall(line)) if name not in known]
    return [(name, address) for name, address in linked + bare if PERSON.fullmatch(name) and not THING.search(name)]


def credits_of(text: str) -> list:
    """
    Args:
        text: A Markdown document.

    Returns:
        (line, name, address) of each person its sections "Credits" name, the
        address None for a name in bold without a link. A person has two or
        more names, each with a capital, none of them a word such as
        "License".
    """
    found = []
    inside = False
    for number, line in prose_lines(text):
        if HEADING.match(line):
            inside = SECTION.match(line) is not None
        elif inside:
            found += [(number, name, address) for name, address in people(line)]
    return found


def usual_addresses(credited: list) -> dict:
    """
    Args:
        credited: (line, name, address) of each credit of a repository.

    Returns:
        Per name the address more than half of its links carry. A
        name without such an address is left out.
    """
    addresses = {}
    for _, name, address in credited:
        if address:
            addresses.setdefault(name, Counter())[address] += 1
    leading = {name: (counts.most_common(1)[0], counts.total()) for name, counts in addresses.items()}
    return {name: address for name, ((address, count), total) in leading.items() if 2 * count > total}


def same_place(address: str | None, usual: str) -> bool:
    """
    Args:
        address: Address of a credit, None without a link.
        usual: The address most credits of that person carry.

    Returns:
        Whether they are one address, or one is a page below the other.
    """
    return address is not None and (f"{address}/".startswith(f"{usual}/") or f"{usual}/".startswith(f"{address}/"))


def credit_mismatches(item, snapshot) -> list:
    """
    Args:
        item: Bound rule; the documents of its files are judged.
        snapshot: Snapshot of the whole tree or index, whose every Markdown
            file is read for the addresses.

    Returns:
        One finding per credit that links a person or project to another
        place than most linked credits of the repository do, and per credit in
        bold without that link.
    """
    documents = [path for path in snapshot.paths() if path.endswith(SUFFIX)]
    snapshot.export(documents)
    credited = {path: credits_of(snapshot.data(path).decode("utf-8", "replace")) for path in documents}
    usual = usual_addresses([credit for path in documents for credit in credited[path]])
    return [
        code_hit(item.binding.rule, path, number, "", snapshot)
        for path in filter(credited.__contains__, item.files)
        for number, name, address in credited[path]
        if name in usual and not same_place(address, usual[name])
    ]
