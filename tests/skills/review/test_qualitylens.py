import json
import os
import subprocess
from types import SimpleNamespace

import pytest

from quality.adapters.unbundled import uncovered_notes
from quality.agent.ledger import fingerprint
from quality.agent.repository import identity
from quality.gate import Hit
from quality.optout import not_covered_notes
from quality.report import Legal
from quality.ruledata import load, locate
from tests.skills.gitcase import committed
from tests.skills.review.support import module

qualitylens = module("qualitylens")
options = module("options")
document = module("document")
target = module("target")

DATA = load(locate(None))
SECRET_TOOL_TEXT = "tool text that stays in memory"


def rule(rule_id: str):
    return next(item for item in DATA.rules if item.id == rule_id)


def hit(rule_id: str, path: str, commit: str | None) -> Hit:
    return Hit(rule(rule_id), path, 3, SECRET_TOOL_TEXT, "", None, "", commit, False, frozenset(), ())


def request(*argv: str):
    return options.parse(["--repo", ".", "--json", *argv])


def change(tmp_path) -> object:
    return SimpleNamespace(repo=SimpleNamespace(root=str(tmp_path)), base="b" * 40)


@pytest.mark.parametrize(
    ("rule_id", "lens"),
    [
        ("coding.unused-import", "quality"), ("legal.external-request", "legal"),
        ("clean.function-length", "architecture"), ("ux.cli-message", "ux"),
    ],
)
def test_a_rule_belongs_to_the_lens_of_its_weight(rule_id, lens):
    assert qualitylens.lens_of(hit(rule_id, "a.py", None), None) == lens


def test_a_ux_finding_outside_the_scope_belongs_to_quality():
    found = hit("ux.cli-message", "tests/a.py", None)
    assert qualitylens.lens_of(found, frozenset({"a.py"})) == "quality"
    assert qualitylens.lens_of(found, frozenset({"tests/a.py"})) == "ux"


def test_the_deep_tier_needs_a_database_and_a_base():
    assert qualitylens.deep_reason(request("--staged", "--db", "/db")) == qualitylens.STAGED_DEEP
    assert qualitylens.deep_reason(request("--base", "main")) == qualitylens.NO_DATABASE
    assert qualitylens.deep_reason(request("--base", "main", "--db", "/db")) is None


def test_without_the_deep_tier_a_diff_leaves_only_its_rules_out(tmp_path):
    fast = qualitylens.options_of(request("--base", "main"), change(tmp_path), DATA, False)
    assert fast.mode == "base"
    assert fast.ref == "b" * 40
    assert "coding.unused-import" in fast.selected
    assert "clean.unreachable-url" in fast.selected
    assert "clean.clones" not in fast.selected
    assert qualitylens.options_of(request("--base", "main"), change(tmp_path), DATA, True).selected is None
    assert qualitylens.options_of(request("--staged"), change(tmp_path), DATA, False).selected is None
    assert qualitylens.options_of(request("--range", "a..b"), change(tmp_path), DATA, False).mode == "base"


def test_a_finding_carries_its_tier_blob_and_commit_but_never_the_tool_text():
    blobs = {("a.py", None): "1" * 40, ("a.py", "c" * 40): "2" * 40}
    current = qualitylens.finding_of(hit("coding.unused-import", "a.py", None), blobs, None)
    history = qualitylens.finding_of(hit("security.secret", "a.py", "c" * 40), blobs, None)
    assert (current["lens"], current["tier"], current["blob"], current["commit"]) == ("quality", "fast", "1" * 40, None)
    assert (history["blob"], history["commit"]) == ("2" * 40, "c" * 40)
    assert SECRET_TOOL_TEXT not in current["message"] + history["message"]


def test_a_rule_whose_unbundled_tool_is_missing_is_skipped_apart_from_a_clean_check():
    missing = uncovered_notes(SimpleNamespace(uncovered={"passledger": "passledger not on PATH"}), DATA.bindings())
    notes = [*missing, *not_covered_notes({"gitleaks": "vendored secrets"}), "vulnerability database: 2026-12-06 abc"]
    outcome = SimpleNamespace(incomplete=[], legal=None, notes=notes)
    results = qualitylens.lens_results(outcome, [], "quality")
    review = document.assemble(results)
    assert review["ran"] == ["quality", "legal", "architecture"]
    assert review["skipped"] == [{"lens": "test.declares-inputs", "reason": "passledger not on PATH"}]
    assert document.exit_code(results) == 0


def test_scores_count_the_findings_left_and_mark_unchecked_licences():
    hits = [hit("clean.function-length", "a.py", None), hit("legal.external-request", "b.py", None)]
    clean = SimpleNamespace(legal=Legal(100, 0, 0))
    assert qualitylens.scores_of(clean, hits) == {"legal": 75, "architecture": 90}
    unchecked = SimpleNamespace(legal=Legal(100, 0, 1))
    assert qualitylens.scores_of(unchecked, [])["legal"] == "~100"
    whole = SimpleNamespace(legal=None)
    assert qualitylens.scores_of(whole, hits) == {"legal": None, "architecture": None}


@pytest.mark.parametrize(("accepted", "left"), [("clean.function-length", 0), ("clean.clones", 1)])
def test_the_ledger_is_read_at_the_commit_the_check_started_from(tmp_path, monkeypatch, accepted, left):
    text = "one\ntwo\nthree\n"
    repo = committed(tmp_path / "work", text)
    here = identity(repo, "HEAD")
    sha1, context = fingerprint(text, 3)
    council = tmp_path / "council"
    council.mkdir()
    monkeypatch.setenv("AGENTS_COUNCIL_ROOT", str(council))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    row = {"rule": accepted, "path": "f", "sha1": sha1, "context": context, "repo_id": here.roots, "origin": here.origin}
    (council / "security-accepted.jsonl").write_text(json.dumps(row) + "\n")
    author = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}

    def checked(_options, _pin):
        subprocess.run(["git", "checkout", "-q", "--orphan", "fresh"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "fresh"], cwd=repo, check=True, env={**os.environ, **author})
        return SimpleNamespace(findings=[hit("clean.function-length", "f", None)], incomplete=[], legal=None, notes=[], interface=None)

    monkeypatch.setattr(qualitylens, "outcome_of", checked)
    asked = options.parse(["--repo", repo, "--json", "--all"])
    results = qualitylens.quality_results(asked, target.resolve(asked, 60), DATA, locate(None))
    found = {result.lens: result.findings for result in results}
    assert len(found["architecture"]) == left
