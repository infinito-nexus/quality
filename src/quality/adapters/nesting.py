import json
from dataclasses import dataclass, field

from quality.adapters.base import Command, Skipped
from quality.gate import code_hit, unread_hit

STEP = 40
TOO_DEEP = "the code nests more than {levels} levels deep, which no structural rule reads"
DEEPEST = {"nthChild": {"position": "n"}}


@dataclass(frozen=True, eq=False)
class Depth(Command):
    """
    A run that only looks for files nested too deep for the rules.

    Args:
        levels: How deep code of its language may nest.
    """

    levels: int = field(kw_only=True)

    def kept(self, _path: str, data: bytes, _snapshot) -> bytes:
        return data if len(data) >= self.levels else b""


def document(rule_id: str, language: str, facts: dict) -> dict:
    """
    Args:
        rule_id: Id of the rule document.
        language: ast-grep language name.
        facts: The entry of the language in shared.yml, of which `root` is
            the kind of its root node and `levels` how deep its code may nest.

    Returns:
        The rule that matches the root of a file with a node that deep below it.
        It walks each file once. A rule that asks for a parent costs the
        square of the depth, since ast-grep walks down from the root for
        every step up. Each util goes STEP levels down, since the parser of
        the rules limits how deep one may nest. The two `not` keep the path
        out of the match.
    """
    steps = facts["levels"] // STEP
    utils = {"level-0": DEEPEST}
    for number in range(1, steps + 1):
        below = {"matches": f"level-{number - 1}"}
        for _level in range(STEP):
            below = {"has": below}
        utils[f"level-{number}"] = below
    deep = {"matches": f"level-{steps}"}
    return {
        "id": rule_id,
        "language": language,
        "severity": "warning",
        "message": TOO_DEEP.format(levels=facts["levels"]),
        "utils": utils,
        "rule": {"kind": facts["root"], "not": {"not": deep}},
    }


def refused(stdout: bytes, command: Depth, rule_id: str, snapshot) -> list:
    """
    Args:
        stdout: ast-grep's JSON stream, one match per file nested too deep.
        command: The chunk that ran, its copies named by index.
        rule_id: The rule on files the parser cannot read in full.
        snapshot: Snapshot holding the files, whose `deep` keeps them away
            from the rules.

    Returns:
        One finding per file and why it stays unchecked. Where that rule does
        not run, the finding is one of the first rule that would have read
        the file.
    """
    paths = {command.files[int(json.loads(line)["file"])] for line in stdout.splitlines()}
    snapshot.deep.update(paths)
    snapshot.unparsed.update(paths)
    hits, reason = [], TOO_DEEP.format(levels=command.levels)
    for path in sorted(paths):
        rules = [item.binding.rule for item in command.bound if path in item.files]
        gap = next((rule for rule in rules if rule.id == rule_id), None)
        hits.append(unread_hit(rules[0], path) if gap is None else code_hit(gap, path, None, reason, snapshot))
        hits.append(Skipped(path, reason))
    return hits
