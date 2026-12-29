from __future__ import annotations

import sys
from pathlib import Path

from quality import QualityError
from quality.ruledata import load, read_yaml, require

FOLDER = "explained"
SKILLS = ("kvb-quality-explain", "kvb-quality-report")
FILE = "rules.md"
PARTS = ("wants", "ends")
PRIVATE = "private"
WEAKNESSES = "security.yml"
HEAD = (
    "# What each rule wants and how a finding is ended",
    "",
    "Made by `make explanations` from the rule catalogue of quality, so a change made here is lost.",
    "",
    "An open finding of a private rule shows strangers a weakness, so only the people the code belongs to may read it.",
    "",
    "| Rule | Weight | Private | What it wants | How a finding is ended |",
    "| --- | --- | --- | --- | --- |",
)


def texts_of(directory: Path) -> dict:
    """
    Args:
        directory: Rule data whose folder FOLDER explains the rules, one file
            per file of the catalogue.

    Returns:
        Each rule id to its PARTS.

    Raises:
        QualityError: Two files explain one rule.
    """
    texts = {}
    for path in sorted((directory / FOLDER).glob("*.yml")):
        told = read_yaml(path)
        twice = sorted(told.keys() & texts.keys())
        if twice:
            raise QualityError(f"rule data: {FOLDER}/{path.name} explains {', '.join(twice)} a second time")
        texts.update(told)
    return texts


def explanations(directory: Path) -> str:
    """
    Args:
        directory: Rule data.

    Returns:
        The text of FILE, one line for each rule of the catalogue. A hosted
        scan reports no other rule. Private are those of WEAKNESSES and each
        one that may report a weakness and says PRIVATE where it is explained.

    Raises:
        QualityError: A rule lacks one of the PARTS has an empty one or one of
            two lines, or a rule that is explained is not in the catalogue.
    """
    texts = texts_of(directory)
    rules = sorted(load(directory).rules, key=lambda rule: rule.id)
    unknown = sorted(texts.keys() - {rule.id for rule in rules})
    if unknown:
        raise QualityError(f"rule data: {FOLDER}/ explains {', '.join(unknown)}, which the catalogue does not hold")
    private = {entry["id"] for entry in read_yaml(directory / WEAKNESSES)} | {rule for rule, told in texts.items() if PRIVATE in told}
    return "\n".join((*HEAD, *(line_of(rule, rule.id in private, require(texts, rule.id, f"{FOLDER}/")) for rule in rules), ""))


def line_of(rule, private: bool, told: dict) -> str:
    where = f"{FOLDER}/ {rule.id}"
    parts = [require(told, part, where) for part in PARTS]
    if not all(isinstance(part, str) and len(part.strip().splitlines()) == 1 for part in parts):
        raise QualityError(f"rule data: {where} needs one line of text for each of {', '.join(PARTS)}")
    return " | ".join(("| `" + rule.id + "`", rule.severity, "yes" if private else "no", *(part.strip().replace("|", "\\|") for part in parts))) + " |"


def write(root: Path) -> None:
    """
    Args:
        root: A checkout of quality, whose SKILLS get the FILE its rules/ makes.
    """
    text = explanations(root / "rules")
    for skill in SKILLS:
        (root / "skills" / skill / FILE).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    write(Path(sys.argv[1]))
