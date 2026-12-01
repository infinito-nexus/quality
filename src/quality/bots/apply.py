import base64
from dataclasses import dataclass
from urllib.parse import quote

from quality import QualityError, printable
from quality.bots.catalogue import CONFIG_DRIFT, load_catalogue
from quality.bots.export import render
from quality.bots.github import TOKEN_VARIABLES, checked_slug, client
from quality.bots.offline import offline_results
from quality.bots.online import (
    NOT_FOUND,
    branch_head,
    evidence_results,
    remote_file,
    remote_of,
    settings_results,
)
from quality.ruledata import locate, require

PR_WHERE = "bots.yml pull_request"


@dataclass(frozen=True)
class Call:
    """
    Args:
        method: PUT, PATCH or POST.
        path: API path below the root.
        document: JSON body, or None.
        purpose: What the call switches on or writes, for the plan.
    """

    method: str
    path: str
    document: dict | None
    purpose: str


@dataclass(frozen=True)
class Plan:
    """
    Args:
        calls: Every write in order: the settings of decision 5 (b), then
            the calls of the one config pull request.
        files: Paths the pull request writes.
        steps: Operator steps no API call can do, such as app installations.
        notes: States quality could not read, such as bot evidence without
            a pull request or a bot switched off in .quality/scanning.yml.
        blocked: Config files that need writing but wait for an existing
            baseline branch to be merged or deleted.
    """

    calls: tuple
    files: tuple
    steps: tuple
    notes: tuple
    blocked: tuple


def setting_calls(remote, off: list) -> list:
    calls = []
    for setting in off:
        enable = setting["enable"]
        path = f"/repos/{remote.slug}{enable['path']}"
        calls.append(Call(enable["method"], path, enable.get("body"), f"switch on {setting['title']}"))
    return calls


def tree_paths(github, remote) -> set:
    document = github.json(f"/repos/{remote.slug}/git/trees/{quote(remote.branch, safe='')}?recursive=1")
    if document.get("truncated"):
        raise QualityError(f"GitHub truncated the tree of {remote.slug}, so the exports would miss manifests")
    return {item["path"] for item in require(document, "tree", "tree") if item.get("type") == "blob"}


def config_files(github, remote, catalogue) -> tuple:
    """
    Args:
        github: The GitHub client.
        remote: The repository as GitHub reports it.
        catalogue: The bot Catalogue.

    Returns:
        (files, steps, uncovered): (path, text, blob sha or None) per export
        the default branch lacks or drifts from, one operator step per other
        missing or ownerless bot file, such as CODEOWNERS, and (bot, reason)
        per bot file check left unchecked.
    """
    paths = tree_paths(github, remote)
    contents = {}

    def read(path: str) -> bytes:
        if path not in contents:
            contents[path] = remote_file(github, remote.slug, path, remote.branch)
        return contents[path][0]

    records, unchecked = offline_results(catalogue, read, paths, remote.scanning, remote.visibility)
    uncovered = [(bot, reason) for _check, bot, reason in unchecked]
    bots = {entry["name"]: entry for entry in catalogue.bots}
    files = []
    steps = []
    for record in records:
        entry = bots[record.bot]
        if "export" not in entry:
            steps.append(f"add {record.path} with a default owner line such as `* @<owner>`")
            continue
        path, text = render(catalogue, entry["export"], paths)
        sha = contents[path][1] if record.check == CONFIG_DRIFT and path in contents else None
        files.append((path, text, sha))
    return files, steps, uncovered


def pull_calls(github, remote, catalogue, files: list) -> tuple:
    """
    Returns:
        (calls, notes): the branch, one contents write per file and the pull
        request; none with a note when the branch exists already.
    """
    if not files:
        return [], []
    spec = catalogue.pull_request
    branch = require(spec, "branch", PR_WHERE)
    existing = github.get(f"/repos/{remote.slug}/git/ref/heads/{quote(branch, safe='/')}")
    if existing.ok():
        return [], [f"branch {branch} exists; merge or delete its pull request, then rerun"]
    if existing.status != NOT_FOUND:
        raise QualityError(f"GitHub answered {existing.status} for branch {branch}")
    base = branch_head(github, remote.slug, remote.branch)
    calls = [Call("POST", f"/repos/{remote.slug}/git/refs", {"ref": f"refs/heads/{branch}", "sha": base}, f"create {branch}")]
    for path, text, sha in files:
        document = {
            "message": require(spec, "message", PR_WHERE).format(path=path),
            "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
            "branch": branch,
        }
        if sha is not None:
            document["sha"] = sha
        calls.append(Call("PUT", f"/repos/{remote.slug}/contents/{quote(path)}", document, f"write {path}"))
    body = {
        "title": require(spec, "title", PR_WHERE),
        "head": branch,
        "base": remote.branch,
        "body": require(spec, "body", PR_WHERE),
    }
    calls.append(Call("POST", f"/repos/{remote.slug}/pulls", body, "open the config pull request"))
    return calls, []


def app_steps(github, remote, missing: list) -> list:
    """
    Args:
        github: The GitHub client.
        remote: The repository as GitHub reports it.
        missing: (bot entry, pull request path) per bot without evidence.

    Returns:
        One operator step per bot: the install URL of an app, which
        GET /apps/<slug> must resolve, or the setup page of any other bot.
    """
    steps = []
    for entry, _path in missing:
        if entry["kind"] != "app":
            steps.append(f"set up {entry['title']}: {require(entry, 'setup', entry['name']).format(repo=remote.slug)}")
            continue
        response = github.get(f"/apps/{quote(entry['install'], safe='')}")
        if not response.ok():
            raise QualityError(f"GET /apps/{entry['install']} answered {response.status}; fix install of {entry['name']}")
        url = require(response.document(), "html_url", f"app {entry['install']}")
        steps.append(f"install {entry['title']}: {url}/installations/new")
    return steps


def build_plan(github, slug: str, catalogue) -> Plan:
    """
    Args:
        github: The GitHub client; only GET requests leave here.
        slug: OWNER/NAME.
        catalogue: The bot Catalogue.

    Returns:
        The plan of every write and operator step the repository needs.
    """
    remote = remote_of(github, slug)
    off, unread = settings_results(github, remote, catalogue)
    files, config_steps, config_gaps = config_files(github, remote, catalogue)
    pulls, pull_notes = pull_calls(github, remote, catalogue, files)
    missing, evidence_gaps = evidence_results(github, remote, catalogue)
    steps = config_steps + app_steps(github, remote, missing)
    unchecked = [f"{name}: {reason}" for name, reason in unread + config_gaps + evidence_gaps]
    notes = tuple(dict.fromkeys(unchecked)) + tuple(pull_notes)
    paths = tuple(path for path, _text, _sha in files)
    blocked = () if pulls else paths
    return Plan(tuple(setting_calls(remote, off) + pulls), paths if pulls else (), tuple(steps), notes, blocked)


def plan_lines(plan: Plan, label: str) -> list:
    lines = [f"{label}: {call.method} {call.path} ({call.purpose})" for call in plan.calls]
    if plan.files:
        lines.append(f"pull request: {', '.join(plan.files)}")
    if plan.blocked:
        lines.append(f"blocked: {', '.join(plan.blocked)}")
    lines += [f"operator: {step}" for step in plan.steps]
    return lines + [f"unchecked: {note}" for note in plan.notes]


def run_plan(github, plan: Plan) -> list:
    """
    Args:
        github: The GitHub client.
        plan: The plan; only its calls are allowed.

    Returns:
        The html_url of the pull request it opened, if any.
    """
    github.allow((call.method, call.path) for call in plan.calls)
    opened = []
    for call in plan.calls:
        response = github.send(call.method, call.path, call.document)
        if call.path.endswith("/pulls"):
            opened.append(require(response.document(), "html_url", "pull request"))
    return opened


def execute_apply(repo: str, write: bool, rules: str | None, environ: dict) -> int:
    """
    Args:
        repo: OWNER/NAME.
        write: True makes the planned calls; False only prints them.
        rules: The --rules value, or None for the packaged rule data.
        environ: The caller's environment with the token.

    Returns:
        0 when nothing is left to do, 1 when calls are planned, operator
        steps remain or config files wait on an existing baseline branch.
    """
    catalogue = load_catalogue(locate(rules).resolve())
    github = client(catalogue.api, environ)
    if github is None:
        raise QualityError(f"quality bots apply needs {' or '.join(TOKEN_VARIABLES)} in the environment")
    plan = build_plan(github, checked_slug(repo), catalogue)
    if not write:
        lines = plan_lines(plan, "plan") + ["quality: dry run, nothing written; --apply makes the planned calls"]
        print("\n".join(printable(line) for line in lines))
        return remaining(plan, plan.calls)
    opened = run_plan(github, plan)
    lines = plan_lines(plan, "applied") + [f"opened: {url}" for url in opened]
    print("\n".join(printable(line) for line in lines))
    return remaining(plan, ())


def remaining(plan: Plan, calls: tuple) -> int:
    """
    Args:
        plan: The plan.
        calls: The calls still to make: all of them on a dry run, none
            once applied.

    Returns:
        1 while calls, operator steps or blocked config files remain, else 0.
    """
    return 1 if calls or plan.steps or plan.blocked else 0
