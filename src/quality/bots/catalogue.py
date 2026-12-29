import datetime
import functools
from dataclasses import dataclass
from pathlib import Path

from quality import QualityError
from quality.ruledata import BOTS_FILE, read_yaml, require

KINDS = ("app", "file", "native")
PUBLIC = "public"
OPT_IN = "opt-in"
REQUIRED = "required"
REQUIRED_FOR = (PUBLIC, OPT_IN)
PRIVATE = (REQUIRED, OPT_IN)
EVIDENCE_KEYS = ("check_run", "file", "default_owner", "setting")
CHECK_RUN_KEYS = ("app", "name", "commit")
DEFAULT_BRANCH = "default-branch"
BOT_KEYS = ("name", "title", "kind", "free_for_public", "source", "checked", "required_for", "private", "evidence")
SETTING_KEYS = ("name", "title", "required_for", "private", "read", "enable")
SECTIONS = ("api", "bots", "settings", "auto_merge", "pull_request", "exports")
AUTO_MERGE_KEYS = ("label", "operator")
ON = "on"
SKIP = "skip"
UNCOVERED = "uncovered"
UNKNOWN_VISIBILITY = "the visibility is unknown without `quality check --github` and a token"
NOT_ON_GITHUB = "no github.com remote, so the GitHub bots do not apply"
MISSING_CONFIG = "bots-missing-config"
CONFIG_DRIFT = "bots-config-drift"
MISSING_EVIDENCE = "bots-missing-evidence"
SETTING_OFF = "bots-setting-off"
AUTOMERGE_GATE = "bots-automerge-gate"
MERGE_PIN = "bots-merge-pin"
MERGE_SIGNATURE = "bots-merge-signature"
WORKFLOW_OWNER = "bots-workflow-owner"
ENVIRONMENT_POLICY = "bots-environment-policy"
AGENT_LOCK = "agents-branch-lock"
AGENT_SECRET = "agents-open-secret"
AGENT_GUIDE = "agents-guide"
AGENT_LABELS = "agents-labels"
AGENT_RIGHTS = "agents-push-rules"
SKILL_FORM = "skills-form"
SKILL_PLACE = "skills-place"


@dataclass(frozen=True)
class Catalogue:
    """
    Args:
        api: GitHub API `url`, per-request `timeout` and `max_bytes`.
        bots: Bot entries of rules/bots.yml.
        settings: Repository setting entries, each with how to read and enable it.
        auto_merge: The `operator` login and the `label` that approves a merge.
        pull_request: Branch, title, commit message and body of the config pull request.
        exports: Export name to its file `path` and template.
        rules_dir: Directory the catalogue was read from.
    """

    api: dict
    bots: tuple
    settings: tuple
    auto_merge: dict
    pull_request: dict
    exports: dict
    rules_dir: Path

    def setting(self, name: str) -> dict:
        for entry in self.settings:
            if entry["name"] == name:
                return entry
        raise QualityError(f"{BOTS_FILE}: no setting named {name!r}")

    def export(self, name: str) -> dict:
        if name not in self.exports:
            raise QualityError(f"{BOTS_FILE}: no export named {name!r}")
        return self.exports[name]


@functools.cache
def load_catalogue(rules_dir: Path) -> Catalogue:
    """
    Args:
        rules_dir: Directory holding rules/bots.yml.

    Returns:
        The validated catalogue.

    Raises:
        QualityError: A section or key is missing or malformed, or a bot that
            is not free for public repositories is required on them.
    """
    document = read_yaml(rules_dir / BOTS_FILE)
    for section in SECTIONS:
        require(document, section, BOTS_FILE)
    bots = tuple(check_bot(entry) for entry in document["bots"])
    settings = tuple(check_setting(entry) for entry in document["settings"])
    for key in AUTO_MERGE_KEYS:
        require(document["auto_merge"], key, f"{BOTS_FILE} auto_merge")
    catalogue = Catalogue(
        document["api"], bots, settings, document["auto_merge"], document["pull_request"], document["exports"], rules_dir
    )
    for entry in bots:
        for name in entry["evidence"].get("setting", []):
            catalogue.setting(name)
        if "export" in entry:
            require(catalogue.export(entry["export"]), "path", f"{BOTS_FILE} exports.{entry['export']}")
    return catalogue


def check_bot(entry: dict) -> dict:
    """
    Args:
        entry: One item of `bots`.

    Returns:
        The entry.

    Raises:
        QualityError: A key is missing or malformed, or the entry is
            required on public repositories without being free there.
    """
    where = entry_name(entry, "bot")
    for key in BOT_KEYS:
        require(entry, key, where)
    check_fields(entry, where)
    check_scope(entry, where)
    if entry["required_for"] == PUBLIC and not entry["free_for_public"]:
        raise QualityError(f"{where}: free_for_public is false, so required_for must be {OPT_IN}")
    evidence = entry["evidence"]
    if not isinstance(evidence, dict) or not evidence or set(evidence) - set(EVIDENCE_KEYS):
        raise QualityError(f"{where}: evidence names one or more of {', '.join(EVIDENCE_KEYS)}")
    check_check_run(evidence.get("check_run"), where)
    if entry["kind"] == "app":
        require(entry, "install", where)
    return entry


def check_check_run(run, where: str) -> None:
    """
    Args:
        run: The bot's `check_run` evidence, or None without one.
        where: The bot entry, for the error.

    Raises:
        QualityError: It names no app, sets another key, or a `commit`
            other than default-branch; without `commit` the check run is
            looked up on the newest pull request's head.
    """
    if run is None:
        return
    if not isinstance(run, dict) or "app" not in run or set(run) - set(CHECK_RUN_KEYS):
        raise QualityError(f"{where}: evidence.check_run names an app and may set {', '.join(CHECK_RUN_KEYS[1:])}")
    if run.get("commit") not in (None, DEFAULT_BRANCH):
        raise QualityError(f"{where}: evidence.check_run commit must be {DEFAULT_BRANCH}")


def entry_name(entry, label: str) -> str:
    name = entry.get("name") if isinstance(entry, dict) else entry
    return f"{BOTS_FILE} {label} {name!r}"


def check_fields(entry: dict, where: str) -> None:
    if entry["kind"] not in KINDS:
        raise QualityError(f"{where}: kind must be one of {', '.join(KINDS)}")
    if not isinstance(entry["free_for_public"], bool):
        raise QualityError(f"{where}: free_for_public must be true or false")
    if not str(entry["source"]).startswith("https://"):
        raise QualityError(f"{where}: source must be an https URL")
    if not isinstance(entry["checked"], datetime.date):
        raise QualityError(f"{where}: checked must be a date")


def check_scope(entry: dict, where: str) -> None:
    if entry["required_for"] not in REQUIRED_FOR:
        raise QualityError(f"{where}: required_for must be one of {', '.join(REQUIRED_FOR)}")
    if entry["private"] not in PRIVATE:
        raise QualityError(f"{where}: private must be one of {', '.join(PRIVATE)}")
    if entry["required_for"] == OPT_IN and entry["private"] == REQUIRED:
        raise QualityError(f"{where}: an opt-in entry cannot be required on private repositories")


def check_setting(entry: dict) -> dict:
    where = entry_name(entry, "setting")
    for key in SETTING_KEYS:
        require(entry, key, where)
    check_scope(entry, where)
    require(entry["read"], "path", f"{where} read")
    require(entry["enable"], "method", f"{where} enable")
    require(entry["enable"], "path", f"{where} enable")
    return entry


def verdict(entry: dict, visibility: str | None, scanning) -> tuple:
    """
    Args:
        entry: A bot or setting entry.
        visibility: `public`, `private` or `internal` as the GitHub API
            reports it, or None when unknown.
        scanning: The repository's Scanning.

    Returns:
        (ON, "") when the entry is checked, (SKIP, "") when the repository
        needs it not, or (UNCOVERED, reason) when it is switched off or its
        requirement depends on a visibility nobody read.
    """
    tool = scanning.tool(entry["name"])
    if tool is not None:
        return (ON, "") if tool.enabled else (UNCOVERED, f"disabled in .quality/scanning.yml: {tool.reason}")
    if entry["private"] == REQUIRED:
        return ON, ""
    if entry["required_for"] == OPT_IN:
        return SKIP, ""
    if visibility is None:
        return UNCOVERED, UNKNOWN_VISIBILITY
    return (ON, "") if visibility == PUBLIC else (SKIP, "")


def rule_of(data, enforcer: str):
    """
    Args:
        data: The run's RuleData.
        enforcer: One of ruledata.BOT_CHECKS.

    Returns:
        The rule naming that enforcer when it runs, else None, so rule data
        without the repo.bots family checks nothing.
    """
    found = [rule for rule in data.rules if rule.enforcer == enforcer]
    if len(found) > 1:
        raise QualityError(f"rule data: exactly one rule must name enforcer {enforcer!r}")
    return found[0] if found and data.runs(found[0]) else None


def not_covered(rule_id: str, name: str, reason: str) -> str:
    return rule_note(rule_id, f"{name}: {reason}")


def rule_note(rule_id: str, reason: str) -> str:
    return f"not_covered: {rule_id}: {reason}"
