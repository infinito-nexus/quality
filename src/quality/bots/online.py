import base64
import binascii
from dataclasses import dataclass, replace
from urllib.parse import quote

from quality import QualityError
from quality.bots.agents.online import agent_hits, agent_rules
from quality.bots.agents.switch import PATH as AGENTS_FILE
from quality.bots.agents.switch import read_switch
from quality.bots.automerge.online import online_rules, policy_hits
from quality.bots.catalogue import (
    DEFAULT_BRANCH,
    MISSING_EVIDENCE,
    NOT_ON_GITHUB,
    ON,
    SETTING_OFF,
    UNCOVERED,
    load_catalogue,
    not_covered,
    rule_note,
    rule_of,
    verdict,
)
from quality.bots.github import TOKEN_VARIABLES, checked_slug, client, hosted
from quality.environment import open_repository, validated_path
from quality.gate import Hit
from quality.ruledata import load, locate, require
from quality.scanning import SCANNING_FILE, Scanning, parse

NO_PULL = "the repository has no pull request yet"
NO_STATE = "GitHub reported no state; the token needs admin rights on the repository"
NOT_FOUND = 404
PAGE_SIZE = 100


@dataclass(frozen=True)
class Remote:
    """
    Args:
        slug: OWNER/NAME.
        document: GET /repos/<slug>.
        visibility: public, private or internal.
        branch: The default branch.
        scanning: `.quality/scanning.yml` of the default branch.
    """

    slug: str
    document: dict
    visibility: str
    branch: str
    scanning: Scanning


@dataclass(frozen=True)
class Connection:
    github: object
    remote: Remote
    catalogue: object


def remote_file(github, slug: str, path: str, branch: str) -> tuple:
    """
    Args:
        github: The GitHub client.
        slug: OWNER/NAME.
        path: File path in the repository.
        branch: Branch to read it from.

    Returns:
        (content, blob sha), or (None, None) when the branch lacks the file.
    """
    response = github.get(f"/repos/{slug}/contents/{quote(path)}?ref={quote(branch, safe='')}")
    if response.status == NOT_FOUND:
        return None, None
    if not response.ok():
        raise QualityError(f"GitHub answered {response.status} for the contents of {path}")
    document = response.document()
    try:
        return base64.b64decode(require(document, "content", path)), require(document, "sha", path)
    except binascii.Error:
        raise QualityError(f"GitHub sent undecodable contents for {path}") from None


def remote_of(github, slug: str) -> Remote:
    document = github.json(f"/repos/{slug}")
    where = f"GET /repos/{slug}"
    branch = require(document, "default_branch", where)
    scanning = parse(remote_file(github, slug, SCANNING_FILE, branch)[0])
    return Remote(slug, document, require(document, "visibility", where), branch, scanning)


def newest_pull(github, slug: str) -> dict | None:
    pulls = github.json(f"/repos/{slug}/pulls?state=all&sort=created&direction=desc&per_page=1")
    return pulls[0] if pulls else None


def branch_head(github, slug: str, branch: str) -> str:
    """
    Args:
        github: The GitHub client.
        slug: OWNER/NAME.
        branch: A branch name.

    Returns:
        The sha of the branch's head commit.
    """
    head = github.json(f"/repos/{slug}/git/ref/heads/{quote(branch, safe='/')}")
    return require(require(head, "object", "ref"), "sha", "ref object")


def check_runs(github, slug: str, ref: str) -> list:
    """
    Args:
        github: The GitHub client.
        slug: OWNER/NAME.
        ref: A commit sha, so every page reads the same commit.

    Returns:
        Every check run of the commit, read page by page until a page
        comes back short.
    """
    path = f"/repos/{slug}/commits/{quote(ref, safe='')}/check-runs?per_page={PAGE_SIZE}"
    runs = []
    page = 1
    while True:
        document = github.json(path if page == 1 else f"{path}&page={page}")
        batch = require(document, "check_runs", f"check runs of {ref}")
        runs += batch
        if len(batch) < PAGE_SIZE:
            return runs
        page += 1


def has_run(runs: list, wanted: dict) -> bool:
    """
    Args:
        runs: Check runs of one commit.
        wanted: The bot's `check_run` evidence: app slug and, for apps that
            run many checks such as GitHub Actions, the check name.

    Returns:
        True when one run comes from that app under that name.
    """
    return any(
        (run.get("app") or {}).get("slug") == wanted["app"] and wanted.get("name") in (None, run.get("name"))
        for run in runs
    )


def evidence_results(github, remote: Remote, catalogue) -> tuple:
    """
    Args:
        github: The GitHub client.
        remote: The repository as GitHub reports it.
        catalogue: The bot Catalogue.

    Returns:
        (missing, uncovered): (bot entry, pull request or branch path) per
        required bot without a check run on the newest pull request's head,
        or on the default branch's head for a bot whose `check_run` says
        `commit: default-branch`, and (bot, reason) per bot left unchecked.
    """
    checked, uncovered = evidence_bots(remote, catalogue)
    on_branch = [entry for entry in checked if entry["evidence"]["check_run"].get("commit") == DEFAULT_BRANCH]
    missing, unread = pull_evidence(github, remote, [entry for entry in checked if entry not in on_branch])
    if on_branch:
        runs = check_runs(github, remote.slug, branch_head(github, remote.slug, remote.branch))
        where = f"github.com/{remote.slug}/tree/{remote.branch}"
        missing += [(entry, where) for entry in on_branch if not has_run(runs, entry["evidence"]["check_run"])]
    return missing, uncovered + unread


def evidence_bots(remote: Remote, catalogue) -> tuple:
    """
    Returns:
        (checked, uncovered): the bot entries with check-run evidence the
        repository needs, and (bot, reason) per such bot left unchecked.
    """
    checked = []
    uncovered = []
    for entry in catalogue.bots:
        if "check_run" in entry["evidence"]:
            state, reason = verdict(entry, remote.visibility, remote.scanning)
            if state == UNCOVERED:
                uncovered.append((entry["name"], reason))
            elif state == ON:
                checked.append(entry)
    return checked, uncovered


def pull_evidence(github, remote: Remote, checked: list) -> tuple:
    """
    Returns:
        (missing, uncovered): (bot entry, pull request path) per bot of
        `checked` without a check run on the newest pull request's head,
        and (bot, NO_PULL) per bot when the repository has no pull request.
    """
    if not checked:
        return [], []
    pull = newest_pull(github, remote.slug)
    if pull is None:
        return [], [(entry["name"], NO_PULL) for entry in checked]
    runs = check_runs(github, remote.slug, pull["head"]["sha"])
    where = f"github.com/{remote.slug}/pull/{pull['number']}"
    return [(entry, where) for entry in checked if not has_run(runs, entry["evidence"]["check_run"])], []


def setting_state(github, remote: Remote, setting: dict) -> bool | None:
    """
    Args:
        github: The GitHub client.
        remote: The repository as GitHub reports it.
        setting: A setting entry; its `read` names the API path below the
            repository and either the `status` that means on or the `field`
            path and the `value` that means on.

    Returns:
        True when on, False when off, None when GitHub reports no state.
    """
    read = setting["read"]
    document = remote.document
    if read["path"]:
        response = github.get(f"/repos/{remote.slug}{read['path']}")
        if "status" in read:
            return status_state(response.status, read["status"])
        document = response.document() if response.ok() else None
    for key in require(read, "field", f"setting {setting['name']} read"):
        document = document.get(key) if isinstance(document, dict) else None
    return None if document is None else document == read["value"]


def status_state(status: int, on: int) -> bool | None:
    if status == on:
        return True
    return False if status == NOT_FOUND else None


def settings_results(github, remote: Remote, catalogue) -> tuple:
    """
    Returns:
        (off, uncovered): the setting entries the repository needs that are
        off, and (setting, reason) per setting left unchecked.
    """
    off = []
    uncovered = []
    for setting in catalogue.settings:
        state, reason = verdict(setting, remote.visibility, remote.scanning)
        value = setting_state(github, remote, setting) if state == ON else None
        if state == UNCOVERED or (state == ON and value is None):
            uncovered.append((setting["name"], reason or NO_STATE))
        elif value is False:
            off.append(setting)
    return off, uncovered


def connect(environ: dict, repo: str | None, rules: str | None) -> Connection | None:
    """
    Args:
        environ: The caller's environment with the token.
        repo: The --repo value, or None for GITHUB_REPOSITORY.
        rules: The --rules value, or None for the packaged rule data.

    Returns:
        The connection with the repository as GitHub reports it, or None
        without a token.
    """
    catalogue = load_catalogue(locate(rules).resolve())
    github = client(catalogue.api, environ)
    if github is None:
        return None
    slug = checked_slug(repo or environ.get("GITHUB_REPOSITORY"))
    return Connection(github, remote_of(github, slug), catalogue)


def checked_hosted(cwd: str, rules: str | None, environ: dict) -> bool:
    """
    Args:
        cwd: Directory inside the checked work tree.
        rules: The --rules value, or None for the packaged rule data.
        environ: The caller's environment.

    Returns:
        True when the checked repository has a github.com remote.
    """
    timeout = load(locate(rules)).limit("git_timeout")
    return hosted(open_repository(cwd, timeout, validated_path(environ), environ))


def online_hit(rule, path: str, name: str) -> Hit:
    return Hit(rule, path, None, name, "", None, name, None, True, frozenset(), ())


def online_outcome(outcome, connection: Connection | None, rules: str | None, selected: list | None, on_github: bool):
    """
    Args:
        outcome: The offline Outcome with the Workflows of the checked side.
        connection: The GitHub connection, or None without a token.
        rules: The --rules value, or None for the packaged rule data.
        selected: The --rule values, or None.
        on_github: True when the checked repository has a github.com remote.

    Returns:
        The outcome with the findings of the online repo.bots and
        repo.agents rules, or with
        a not_covered note per online rule without a github.com remote or
        without a token.
    """
    data = load(locate(rules)).select(selected)
    evidence, setting = rule_of(data, MISSING_EVIDENCE), rule_of(data, SETTING_OFF)
    active = [rule for rule in (evidence, setting) if rule is not None] + online_rules(data) + agent_rules(data)
    if not on_github or connection is None:
        reason = NOT_ON_GITHUB if not on_github else f"no {' or '.join(TOKEN_VARIABLES)} in the environment"
        notes = [rule_note(rule.id, reason) for rule in active]
        return replace(outcome, notes=[*outcome.notes, *(note for note in notes if note not in outcome.notes)])
    hits, notes = evidence_hits(evidence, connection)
    found, uncovered = setting_hits(setting, connection)
    findings = [*outcome.findings, *hits, *found]
    notes = [*outcome.notes, *notes, *uncovered]
    for workflows in outcome.workflows:
        merging, unread = policy_hits(data, connection.github, connection.remote, connection.catalogue.auto_merge, workflows)
        locks, refused = agent_results(data, connection, workflows.agents)
        findings += merging + locks
        notes += unread + refused
    return replace(outcome, findings=findings, notes=notes)


def agent_results(data, connection: Connection, agents) -> tuple:
    """
    Args:
        data: The run's RuleData.
        connection: The GitHub connection.
        agents: The Agents of the checked side, or None without its file.

    Returns:
        (hits, notes) of the online repo.agents rules; none when neither the
        checked side nor the default branch declares agents, so a change that
        deletes .quality/agents.yml is still judged.
    """
    if not agent_rules(data):
        return [], []
    github, remote = connection.github, connection.remote
    if agents is None:
        content = remote_file(github, remote.slug, AGENTS_FILE, remote.branch)[0]
        agents = None if content is None else read_switch(content)
    return ([], []) if agents is None else agent_hits(data, github, remote, agents)


def evidence_hits(rule, connection: Connection) -> tuple:
    if rule is None:
        return [], []
    missing, uncovered = evidence_results(connection.github, connection.remote, connection.catalogue)
    hits = [online_hit(rule, f"{path}/{entry['name']}", entry["name"]) for entry, path in missing]
    return hits, [not_covered(rule.id, name, reason) for name, reason in uncovered]


def setting_hits(rule, connection: Connection) -> tuple:
    if rule is None:
        return [], []
    off, uncovered = settings_results(connection.github, connection.remote, connection.catalogue)
    where = f"github.com/{connection.remote.slug}/settings"
    hits = [online_hit(rule, f"{where}/{entry['name']}", entry["name"]) for entry in off]
    return hits, [not_covered(rule.id, name, reason) for name, reason in uncovered]
