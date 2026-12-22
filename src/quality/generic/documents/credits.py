import re
from collections import Counter

from quality.gate import code_hit
from quality.generic.markdown import prose_lines

SUFFIX = ".md"
SECTION = re.compile(r"##+[ \t]+credits[ \t]*$", re.IGNORECASE)
HEADING = re.compile(r"##+[ \t]")
LINKED = re.compile(r"\[([^\[\]]+)\]\((https?://[^()\[\]\s]+)\)")
BARE = re.compile(r"(?<!\])\*\*([^*\[\]]+)\*\*(?!\()")
PERSON = re.compile(r"[A-Z][\w'-]*(?:\s+[A-Z][\w'-]*)+")


def credits_of(text: str) -> list:
    """
    Args:
        text: A Markdown document.

    Returns:
        (line, name, address) of each person its sections "Credits" name, the
        address None for a name in bold without a link. A person has two or
        more names, each with a capital and without a dot, which keeps
        products apart.
    """
    found = []
    inside = False
    for number, line in prose_lines(text):
        if HEADING.match(line):
            inside = SECTION.match(line) is not None
        elif inside:
            linked = [(name.strip(" *_"), address) for name, address in LINKED.findall(line)]
            known = {name for name, _ in linked}
            bare = [(name.strip(), None) for name in BARE.findall(line) if name.strip() not in known]
            found += [(number, name, address) for name, address in linked + bare if PERSON.fullmatch(name)]
    return found


def credit_mismatches(item, snapshot) -> list:
    """
    Args:
        item: Bound rule; the documents of its files are judged.
        snapshot: Snapshot of the whole tree or index, whose every Markdown
            file is read for the addresses.

    Returns:
        One finding per credit that links a person to another address than
        most credits of the repository do, and per credit in bold without the
        link other credits of that person carry.
    """
    documents = [path for path in snapshot.paths() if path.endswith(SUFFIX)]
    snapshot.export(documents)
    credited = {path: credits_of(snapshot.data(path).decode("utf-8", "replace")) for path in documents}
    addresses = {}
    for rows in credited.values():
        for _, name, address in rows:
            if address:
                addresses.setdefault(name, Counter())[address] += 1
    usual = {name: counts.most_common(1)[0][0] for name, counts in addresses.items()}
    return [
        code_hit(item.binding.rule, path, number, "", snapshot)
        for path in item.files
        for number, name, address in credited[path]
        if name in usual and address != usual[name]
    ]
