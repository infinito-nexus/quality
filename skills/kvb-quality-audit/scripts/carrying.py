import hashlib
import json
import re
from pathlib import Path

from docscope import entries
from objects import genuine, store
from rundir import (
    BLOCKING,
    EVIDENCE,
    FINDINGS,
    LEDGER,
    MARKER,
    SEVERITIES,
    binding,
    contents,
    run_dir,
    states,
)
from scope import POINTERS, Usage, changed

TREE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
ATTESTED = frozenset({"pass", "partial", "blocked"})
SETTLED = frozenset({"confirmed", "rejected"})
READ = frozenset({"covered", "candidate"})
SAME = ("upstream", "profile")
LABELS = frozenset({"subsystem", "attack_class"})
DAMAGED = (ValueError, KeyError, TypeError, AttributeError, RecursionError)


def carried(root: Path, folder: Path, plan: dict) -> list[dict]:
    """
    Args:
        root: The target's work tree.
        folder: The output directory, which still holds the earlier runs.
        plan: The derived plan, its `carry` the tree --carry names or None.

    Returns:
        Per earlier run, the one of plan["carry"] first and then the one it
        carried from itself, its tree, the sha256 of its files, the units
        and records that still hold and the ids of those `due` a new
        judgement. One holds while every
        file it rests on is a regular file of the plan's tree and the same as
        in its own. A newer run always answers for its own units and records,
        so an older judgement of one never comes back.
    """
    chain, tree = [], plan["carry"]
    if tree is None:
        return chain
    regular = {name for name, mode in entries(root, plan["tree"]).items() if mode not in POINTERS}
    try:
        while tree is not None:
            if tree == plan["tree"] or tree in {run["tree"] for run in chain}:
                raise Usage(f"--carry {tree}: an audit never carries from its own tree")
            run = attested(folder, plan, tree)
            genuine(root, [tree], store(folder, plan["tree"]))
            chain.append(run | {"same": regular.difference(changed(root, tree, plan["tree"]))})
            tree = run["carry"]
        unbroken(chain)
        return holding(chain)
    except DAMAGED as error:
        raise Usage(f"the audit of {tree or plan['carry']} is no attestation to carry from ({type(error).__name__})") from None


def unbroken(chain: list[dict]) -> None:
    """
    Args:
        chain: What attested() returns per earlier run, newest first.

    Raises:
        Usage when one of them rested on other runs, or on other files of
        them, than the chain holds behind it now.
    """
    for index, one in enumerate(chain):
        older = {run["tree"]: run["sha256"] for run in chain[index + 1 :]}
        differing = [tree for tree in {**one["sources"], **older} if one["sources"].get(tree) != older.get(tree)]
        if differing:
            raise Usage(f"the audit of {', '.join(differing)} was replaced or left out after that of {one['tree']} carried from it")


def attested(folder: Path, plan: dict, tree: str) -> dict:
    """
    Args:
        folder: The output directory.
        plan: The derived plan.
        tree: The tree of an earlier audit.

    Returns:
        That audit's tree, units, records, the sha256 of every EVIDENCE file,
        the same of every audit it carried from as `sources` and the tree it
        named itself, or None there, once its attestation is one of a full audit with the
        plan's upstream and profile, names the sha256 of every EVIDENCE file
        and answers the request its run is bound to, and every confirmed
        record names its severity.
    """
    if not TREE.fullmatch(tree):
        raise Usage(f"--carry wants the full id of an audited tree, got {tree!r}")
    name = f"attestation-{tree}.json"
    document = json.loads(contents(folder, (name,))[name])
    if document["tree"] != tree or document["verdict"] not in ATTESTED or any(document[key] != plan[key] for key in SAME):
        raise Usage(f"{folder / name} attests no full audit of that tree with this upstream and profile")
    files = contents(run_dir(folder, document), (MARKER, *EVIDENCE))
    request = document if "carry" in document else document | {"carry": None, "sources": {}}
    digests = named(files, document["sha256"], f"of {tree} is no longer the one {name} names")
    judgements = {"units": json.loads(files[LEDGER]), "records": json.loads(files[FINDINGS])}
    if json.loads(files[MARKER]) != binding(request) or not grades(judgements["records"]).issubset(SEVERITIES):
        raise ValueError(name)
    return {"tree": tree, "carry": request["carry"], "sha256": digests, "sources": request["sources"]} | judgements


def grades(records: list[dict]) -> set[str]:
    """
    Args:
        records: Findings records of an earlier audit.

    Returns:
        The severities of its confirmed ones.
    """
    return {item["severity"]["overall_severity"] for item in records if item["verdict"] == "confirmed"}


def named(files: dict[str, bytes], digests: dict, refusal: str) -> dict[str, str]:
    """
    Args:
        files: The bytes of every EVIDENCE file.
        digests: The sha256 of each its attestation names.
        refusal: What the Usage says behind the name of one that differs.

    Returns:
        The sha256 of each.
    """
    found = {part: hashlib.sha256(files[part]).hexdigest() for part in EVIDENCE}
    for part in EVIDENCE:
        if found[part] != digests[part]:
            raise Usage(f"{part} {refusal}")
    return found


def holding(chain: list[dict]) -> list[dict]:
    """
    Args:
        chain: The earlier runs, newest first, each with the files that are
            the `same` in the plan's tree.

    Returns:
        The tree and sha256 of each, what of it still holds and what is due. A unit
        holds only with every record it led to, whichever run that record is
        from.
    """
    records = parted(chain, "records", "fingerprint", lambda item, same: item["verdict"] in SETTLED and places(item) <= same)
    held = {item["fingerprint"] for kept, _due in records for item in kept}
    units = parted(chain, "units", "coverage_id", lambda unit, same: read(unit) and rests(unit) <= same and results(unit) <= held)
    return [
        {"tree": run["tree"], "sha256": run["sha256"], "units": own[0], "records": kept[0], "due": {"units": own[1], "records": kept[1]}}
        for run, own, kept in zip(chain, units, records, strict=True)
    ]


def parted(chain: list[dict], kind: str, key: str, holds) -> list[tuple[list, list]]:
    """
    Args:
        chain: The earlier runs, newest first.
        kind: `units` or `records`.
        key: The field that identifies one across runs.
        holds: Tells from an entry and its run's `same` files whether it holds.

    Returns:
        Per run, of the entries no newer run names, those that hold and the
        ids of the others.
    """
    seen, runs = set(), []
    for run in chain:
        kept, due = [], []
        for entry in run[kind]:
            if entry[key] in seen:
                continue
            if holds(entry, run["same"]):
                kept.append(entry)
            else:
                due.append(entry[key])
        runs.append((kept, due))
        seen |= {entry[key] for entry in run[kind]}
    return runs


def places(item: dict) -> set[str]:
    """
    Returns:
        Every file the record names: in its trace, its evidence and the
        changes its remedy proposes.
    """
    remedy = item["remediation"] if "remediation" in item else {}
    changes = remedy["code_changes"] if "code_changes" in remedy else []
    named = {place["file"] for part in ("trace", "evidence") if part in item for place in item[part]}
    return named | {change["file_name"] for change in changes}


def unsettled(sources: list[dict]) -> bool:
    """
    Args:
        sources: What carried() returns.

    Returns:
        Whether an earlier run leaves a judgement due or hands over a
        confirmed finding that blocks the release.
    """
    return any(run["due"]["units"] or run["due"]["records"] or not grades(run["records"]).isdisjoint(BLOCKING) for run in sources)


def rests(unit: dict) -> set[str]:
    """
    Returns:
        Every file the unit rests on: where it started, what it and its
        archived attempts read, and what its references but the LABELS point
        into.
    """
    read_paths = {path for state in states([unit]) for path in state["reviewed_paths"]}
    pointed = {ref.partition("#")[0] for key, ref in unit["canonical_refs"].items() if key not in LABELS}
    return read_paths | set(unit["starting_paths"]) | pointed


def results(unit: dict) -> set[str]:
    return {name for state in states([unit]) for name in state["result_fingerprints"]}


def read(unit: dict) -> bool:
    return all(state["status"] in READ for state in states([unit]))


def outline(sources: list[dict]) -> list[dict]:
    """
    Returns:
        What the audit agents get of carried(): the tree of each earlier run,
        the ids of the units and records nobody reads again and of those due
        a new judgement.
    """
    return [
        {
            "tree": run["tree"],
            "units": [unit["coverage_id"] for unit in run["units"]],
            "records": [item["fingerprint"] for item in run["records"]],
            "due": run["due"],
        }
        for run in sources
    ]
