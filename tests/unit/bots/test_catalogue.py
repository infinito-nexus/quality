import datetime
import shutil

import pytest
import yaml

from quality import QualityError
from quality.bots.catalogue import KINDS, OPT_IN, PUBLIC, load_catalogue
from tests.unit.bots.support import RULES, catalogue

BOTS = {"coderabbit", "greptile", "strix", "vercel", "dependabot", "codeowners", "codeql", "scorecard"}
REQUIRED_ON_PUBLIC = {"coderabbit", "dependabot", "codeowners", "codeql", "scorecard"}


def edited_rules(tmp_path, change) -> object:
    rules = tmp_path / "rules"
    shutil.copytree(RULES, rules)
    document = yaml.safe_load((rules / "bots.yml").read_text(encoding="utf-8"))
    change(document)
    (rules / "bots.yml").write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return rules


def test_catalogue_lists_the_eight_bots_of_decision_1():
    bots = catalogue().bots
    assert {entry["name"] for entry in bots} == BOTS
    for entry in bots:
        assert entry["kind"] in KINDS, entry["name"]
        assert isinstance(entry["free_for_public"], bool), entry["name"]
        assert entry["source"].startswith("https://"), entry["name"]
        assert isinstance(entry["checked"], datetime.date), entry["name"]
        assert entry["required_for"] in (PUBLIC, OPT_IN), entry["name"]
        assert entry["evidence"], entry["name"]


def test_required_bots_are_those_free_for_public():
    bots = catalogue().bots
    assert {entry["name"] for entry in bots if entry["required_for"] == PUBLIC} == REQUIRED_ON_PUBLIC
    assert all(entry["free_for_public"] for entry in bots if entry["required_for"] == PUBLIC)


def test_free_for_public_guard_refuses_a_paid_bot_required_on_public(tmp_path):
    def require_greptile(document: dict) -> None:
        for entry in document["bots"]:
            if entry["name"] == "greptile":
                entry["required_for"] = PUBLIC

    rules = edited_rules(tmp_path, require_greptile)
    with pytest.raises(QualityError, match="free_for_public is false, so required_for must be opt-in"):
        load_catalogue(rules.resolve())


def test_opt_in_bot_required_on_private_is_refused(tmp_path):
    def require_vercel(document: dict) -> None:
        for entry in document["bots"]:
            if entry["name"] == "vercel":
                entry["private"] = "required"

    rules = edited_rules(tmp_path, require_vercel)
    with pytest.raises(QualityError, match="opt-in entry cannot be required on private"):
        load_catalogue(rules.resolve())


def test_bot_without_check_date_is_refused(tmp_path):
    def drop_date(document: dict) -> None:
        del document["bots"][0]["checked"]

    rules = edited_rules(tmp_path, drop_date)
    with pytest.raises(QualityError, match="missing key 'checked'"):
        load_catalogue(rules.resolve())


@pytest.mark.parametrize(
    ("run", "message"),
    [
        ({"app": "github-actions", "commit": "pull-request"}, "commit must be default-branch"),
        ({"app": "github-actions", "branch": "main"}, "names an app and may set name, commit"),
        ({"name": "Scorecard analysis"}, "names an app and may set name, commit"),
    ],
)
def test_malformed_check_run_evidence_is_refused(tmp_path, run: dict, message: str):
    def set_run(document: dict) -> None:
        document["bots"][-1]["evidence"]["check_run"] = run

    with pytest.raises(QualityError, match=message):
        load_catalogue(edited_rules(tmp_path, set_run).resolve())


def test_every_app_names_its_install_slug_and_every_setting_resolves():
    loaded = catalogue()
    assert all(entry.get("install") for entry in loaded.bots if entry["kind"] == "app")
    names = {setting["name"] for setting in loaded.settings}
    assert names == {
        "vulnerability-alerts",
        "dependabot-security-updates",
        "secret-scanning",
        "push-protection",
        "private-vulnerability-reporting",
    }
