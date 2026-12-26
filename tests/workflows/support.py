import importlib.util
import os
import re
import shlex
import subprocess
from itertools import groupby, pairwise, takewhile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
FILES = ["ort.yml", "quality.yml", "release.yml", "tests.yml", "tool.yml", "update.yml"]
ORT_PIN = WORKFLOWS.parent / "ort" / "image"
SIGNERS_FILE = ROOT / ".github" / "release-signers.asc"
DEFAULT_BRANCH = "github.event.repository.default_branch"
QUALITY_BIN = "$RUNNER_TEMP/quality/bin/quality"
SANDBOX = ("sudo", "unshare", "--net", "--")
SHALLOW_CHECK = 'test "$(git rev-parse --is-shallow-repository)" = false'
FINDINGS_ONLY = 'test "$status" -le 1'
COPY_CHECKOUT = ("cp", "-a", "--", "$GITHUB_WORKSPACE/.")
VOLUME_FLAGS = {"-v", "--volume"}
TOOL_NAMES = ("ruff", "shellcheck", "ast-grep", "yq")
NOT_TOOL_NAMES = ("", "Ruff", "1ruff", "-rf", "../ruff", "ruff;id", "ruff x", "$(id)", "ruff/x", "ruff\nid")
ORT_COMMANDS = {"analyze", "evaluate", "report"}
OPERATORS = {";", "&&", "||", "|", "&"}
RELATIVE = re.compile(r"[\w.-]+(?:/[\w.-]+)*")
FULL_SHA = "0123456789abcdef0123456789abcdef01234567"
NOT_SHAS = ("main", "v1.0.0", FULL_SHA[:-1], FULL_SHA.upper(), FULL_SHA + "0", f"{FULL_SHA};", f"{FULL_SHA}/../evil", f"evil/{FULL_SHA}")
DOCKER_RUNS = (("docker", "run"), ("docker", "container", "run"))
CALLER_CONTEXTS = ("inputs", "github")
PIN_CHECK = 'image="$(python3 .github/ort/pin.py check .github/ort/image)"'
PIN_UPDATE = "python3 .github/ort/pin.py update .github/ort/image"
NOTICES_KEEP = 'cp -- flake.lock "$RUNNER_TEMP/flake.lock.before"'
NOTICES_MOVE = (
    'python3 .github/update/notices.py "$RUNNER_TEMP/flake.lock.before" flake.lock'
    " service/web/quality_web/templates/notices.html.j2"
)
IMAGE_VERSIONS = "python3 .github/release/image_versions.py ."
ORT_EXCLUDES = "yq -o=json 'explode(.)' rules/legal.yml | python3 .github/ort/excludes.py > \"$RUNNER_TEMP/ort-project/.ort.yml\""
SUITE = "nix develop --command make test-unit test-integration test-service"
UPDATE_SUITE = f"{SUITE} TEST_NEEDS=fail"
USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s*(\S+)(.*)$")
PIP = re.compile(r"\bpip3?\s+install\b|-m\s+pip\b")
FLAKE_BUILD = 'nix build "github:infinito-nexus/quality/${QUALITY_REF}#default"'
FLAKE_RUN = 'nix shell "github:infinito-nexus/quality/${QUALITY_REF}#${TOOL}" --command "$TOOL" "${words[@]}"'
FETCHED = "$RUNNER_TEMP/quality-workflow/"
SCRIPT_HEADER = ("#!/usr/bin/env bash", "set -eo pipefail")
TRUSTED_REFS = {"inputs.quality-ref", "job.workflow_sha"}
EXPRESSION = re.compile(r"\$\{\{(.*?)\}\}")
CONTEXT = re.compile(r"\b[a-z_]+(?:\.[\w-]+|\[[^\]]*\])+")
PR_ACTIONS = {"actions/checkout", "actions/download-artifact", "peter-evans/create-pull-request"}
PR_WRITES = {"contents", "pull-requests"}
SECURITY_EVENTS = "security-events"
UPLOAD_SARIF = "github/codeql-action/upload-sarif@"
SARIF_SCAN = 'check --all --db "$RUNNER_TEMP/quality-db" --sarif "$RUNNER_TEMP/quality.sarif"'
SARIF_EVENTS = ("github.event_name == 'pull_request'", "github.ref_name == github.event.repository.default_branch")


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def triggers(workflow: dict) -> dict:
    return workflow[True]


def script_of(job: dict) -> str:
    return "\n".join(map(run_of, job.get("steps", [])))


def contexts(value: str) -> set:
    """
    Returns:
        The context references, such as inputs.tool, of every expression in
        the value.
    """
    return {reference for expression in EXPRESSION.findall(value) for reference in CONTEXT.findall(expression)}


def resolved(value: str, known: dict) -> str:
    """
    Args:
        value: A workflow value holding one expression of context
            references joined by ||.
        known: The value of each context reference at run time; any other
            reference, or a term that is no plain reference, is empty.

    Returns:
        What GitHub evaluates the expression to: its first non-empty term.
    """
    [expression] = EXPRESSION.findall(value)
    found = [known.get(term.strip(), "") for term in expression.split("||")]
    return next((item for item in found if item), "")


def omitted_inputs(workflow: dict) -> dict:
    """
    Returns:
        The value each optional input of a reusable workflow takes when its
        caller leaves it out, by its context reference.
    """
    inputs = (triggers(workflow).get("workflow_call") or {}).get("inputs") or {}
    return {f"inputs.{name}": spec.get("default", "") for name, spec in inputs.items() if not spec.get("required")}


def words(line: str) -> list:
    """
    Returns:
        The words and control operators of one shell line as bash splits
        them, quotes removed, up to the first word that starts with #,
        where bash starts a comment.
    """
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(takewhile(lambda word: not word.startswith("#"), lexer))


def commands(script: str) -> list:
    """
    Returns:
        The words of each simple command of a run script, split at line
        ends and at control operators.
    """
    return [list(group) for line in script.splitlines() for operator, group in groupby(words(line), OPERATORS.__contains__) if not operator]


def pairs(script: str) -> set:
    """
    Returns:
        Each two adjacent words of one command of the script, such as an
        option and its value.
    """
    return {pair for command in commands(script) for pair in pairwise(command)}


def fails_on_a_missing_need(command: list) -> bool:
    """
    Args:
        command: Words of a command that starts make.

    Returns:
        True when every pytest make would start for it is told so. It gets
        no option of a make these tests may run under.
    """
    arguments = command[command.index("make") + 1 :]
    env = {"PATH": os.environ["PATH"]}
    planned = subprocess.run(["make", "-n", *arguments], cwd=ROOT, env=env, capture_output=True, text=True, check=True).stdout
    started = [line for line in planned.splitlines() if "-m pytest" in line]
    return bool(started) and all(("--missing-need", "fail") in pairs(line) for line in started)


def exported(script: str, sink: str) -> dict:
    """
    Args:
        script: A run script.
        sink: The file the script appends NAME=value lines to, as the
            script spells it, such as $GITHUB_ENV.

    Returns:
        The value of each name an echo command of the script appends to the
        sink.
    """
    lines = [command[1] for command in commands(script) if command[0] == "echo" and command[2:] == [">>", sink]]
    return dict(line.split("=", 1) for line in lines)


def expands(value: str, name: str) -> bool:
    return value in {f"${name}", f"${{{name}}}"}


def as_shell(value: str) -> str:
    return value.replace("${{ runner.temp }}", "$RUNNER_TEMP")


def substituted(script: str) -> dict:
    """
    Returns:
        The commands each `NAME="$(...)"` assignment of the script runs,
        by NAME.
    """
    assignments = [command[0].split("=", 1) for command in commands(script) if len(command) == 1 and "=" in command[0]]
    return {name: commands(value[2:-1]) for name, value in assignments if value.startswith("$(") and value.endswith(")")}


def called_script(step: dict):
    """
    Returns:
        The file of this repository a step's run calls as its only word,
        from the checkout or, for a workflow that fetches its own commit,
        from below $RUNNER_TEMP/quality-workflow; None for any other run.
    """
    found = commands(step.get("run", ""))
    if [len(command) for command in found] != [1]:
        return None
    path = found[0][0].removeprefix(FETCHED)
    return ROOT / path if plain(path) and (ROOT / path).is_file() else None


def run_of(step: dict) -> str:
    """
    Returns:
        The shell a step runs: its run block, or the body of the script it
        calls after the header that makes bash run it as GitHub runs a run
        block.
    """
    script = called_script(step)
    if script is None:
        return step.get("run", "")
    lines = script.read_text(encoding="utf-8").splitlines()
    header = len(list(takewhile(lambda pair: pair[0] == pair[1], zip(lines, SCRIPT_HEADER))))
    return "\n".join(lines[header:])


def begins(command: list, argv: tuple) -> bool:
    return command[: len(argv)] == list(argv)


def starts(script: str, *argv: str) -> bool:
    """
    Returns:
        True where a command of the script begins with the words.
    """
    return any(begins(command, argv) for command in commands(script))


def calls(script: str, *argv: str) -> bool:
    """
    Returns:
        True where a command of the script holds the words in a row, as a
        sandbox wrapper holds the command it runs.
    """
    return any(begins(command[at:], argv) for command in commands(script) for at in range(len(command)))


def gates(step: dict) -> bool:
    return calls(run_of(step), QUALITY_BIN, "check", "--base")


def sandboxed(script: str) -> bool:
    """
    Returns:
        True where the script runs quality and every command that does runs
        it inside the network-less sandbox.
    """
    found = [command for command in commands(script) if QUALITY_BIN in command]
    return bool(found) and all(begins(command, SANDBOX) for command in found)


def notices_only(script: str) -> bool:
    found = commands(script)
    return bool(found) and all(len(command) > 1 and command[0] == "echo" and command[1].startswith("::notice::") for command in found)


def required_pattern(command: list, variable: str):
    """
    Returns:
        The pattern of a command `if [[ ! "$VARIABLE" =~ PATTERN ]]`; None
        for any other command.
    """
    return command[5] if begins(command, ("if", "[[", "!", f"${variable}", "=~")) and command[6:] == ["]]"] else None


def anchored(pattern) -> bool:
    """
    Returns:
        True for a bash =~ pattern bound to the whole value: =~ searches,
        so an unanchored pattern accepts any value that merely contains a
        match.
    """
    return bool(pattern) and pattern.startswith("^") and pattern.endswith("$") and not pattern.endswith("\\$")


def verifier_of(jobs: dict) -> str:
    """
    Returns:
        The one job that runs the gate script of the default branch.
    """
    [name] = [name for name, job in jobs.items() if starts(script_of(job), "git", "show", "$GATE")]
    return name


def versioned(jobs: dict) -> dict:
    """
    Args:
        jobs: The jobs of a workflow.

    Returns:
        Those that check the image versions, by name.
    """
    return {name: job for name, job in jobs.items() if IMAGE_VERSIONS in {step.get("run") for step in job["steps"]}}


def ort_pin():
    """
    Returns:
        The module of .github/ort/pin.py, whose parsed() reads the pin file.
    """
    spec = importlib.util.spec_from_file_location("ort_pin", ORT_PIN.with_name("pin.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def reads_the_pin(step: dict) -> bool:
    return starts(run_of(step), *words(PIN_CHECK))


def volumes(command: list) -> list:
    """
    Returns:
        The value of every -v or --volume option of a docker run command.
    """
    spaced = [value for flag, value in pairwise(command) if flag in VOLUME_FLAGS]
    return spaced + [word.split("=", 1)[1] for word in command if word.startswith("--volume=")]


def checkout_mounts(job: dict) -> list:
    """
    Returns:
        The source, target and options of every docker run volume of the
        job whose source lies in the checkout.
    """
    mounts = [volume.split(":") for step in job["steps"] for command in docker_runs(step) for volume in volumes(command)]
    return [mount for mount in mounts if mount[0].startswith("$GITHUB_WORKSPACE")]


def runs_ort(step: dict, name: str) -> bool:
    return name in map(ort_command, docker_runs(step))


def plain(path: str) -> bool:
    """
    Returns:
        True for a path inside the workspace: no expansion, substitution,
        quote, operator, absolute start or parent step.
    """
    return bool(RELATIVE.fullmatch(path)) and ".." not in path.split("/")


def copies(command: list, origin: str) -> bool:
    """
    Args:
        command: Words of one shell command.
        origin: Directory every source must lie below, as the script spells
            it, such as $RUNNER_TEMP/flake-lock.

    Returns:
        True for `cp -- <source>... <target>` whose sources are plain paths
        below the origin and whose target is a plain path, the workspace
        itself where it takes several sources, where each source lands at
        the path it has below the origin, so no file takes another's place.
    """
    head, sources, target = command[:2], command[2:-1], command[-1]
    return head == ["cp", "--"] and bool(sources) and landed(sources, origin, target) and plain(target) and (target == "." or len(sources) == 1)


def landed(sources: list, origin: str, target: str) -> bool:
    """
    Args:
        sources: The source words of one cp command.
        origin: Directory every source must lie below.
        target: The cp target word.

    Returns:
        True where every source is a plain path below the origin that lands
        at the path it has there: its file name for a copy to the
        workspace itself, else the target.
    """
    below = [source.removeprefix(f"{origin}/") for source in sources]
    fetched = all(source != path and plain(path) for source, path in zip(sources, below))
    return fetched and all(path == (Path(path).name if target == "." else target) for path in below)


def copied(command: list) -> list:
    """
    Args:
        command: Words of one command copies() accepts.

    Returns:
        The workspace paths the command writes.
    """
    *sources, target = command[2:]
    return [Path(source).name for source in sources] if target == "." else [target]


def docker_run(command: list):
    """
    Returns:
        The words from the first docker run of a command on, wherever a
        wrapper such as sudo, env or time puts it; None without one.
    """
    starts_at = [at for at in range(len(command)) if any(begins(command[at:], prefix) for prefix in DOCKER_RUNS)]
    return command[starts_at[0] :] if starts_at else None


def docker_runs(step: dict) -> list:
    return [run for run in map(docker_run, commands(run_of(step))) if run]


def ort_command(command: list):
    """
    Returns:
        The word after "$ORT_IMAGE" in a docker run command, the ORT command
        it runs; None where it runs no such image.
    """
    return command[command.index("$ORT_IMAGE") + 1] if "$ORT_IMAGE" in command[:-1] else None


def cache_steps(job: dict) -> list:
    """
    Returns:
        The index of every actions/cache step of the job.
    """
    return [at for at, step in enumerate(job["steps"]) if step.get("uses", "").startswith("actions/cache/")]


def cache_keys(job: dict) -> list:
    """
    Returns:
        The key and restore-keys of every actions/cache step of the job.
    """
    caches = [job["steps"][at]["with"] for at in cache_steps(job)]
    return [settings[key] for settings in caches for key in ("key", "restore-keys") if key in settings]


def uses(step: dict, action: str) -> bool:
    return step.get("uses", "").startswith(f"{action}@")


def writer_of(jobs: dict) -> str:
    """
    Returns:
        The one job that sets permissions of its own.
    """
    [name] = [name for name, job in jobs.items() if "permissions" in job]
    return name


def handed_to(jobs: dict, name: str) -> dict:
    """
    Returns:
        The one artifact upload step of the jobs the named job needs.
    """
    [step] = [step for parent in ancestors(jobs, name) for step in jobs[parent]["steps"] if uses(step, "actions/upload-artifact")]
    return step


def image_index(jobs: dict) -> str:
    """
    Returns:
        The one job after the image job that outputs a digest.
    """
    [name] = [name for name, job in jobs.items() if "image" in ancestors(jobs, name) and "digest" in job.get("outputs", {})]
    return name


def every_step() -> list:
    return [step for name in FILES for job in load(name)["jobs"].values() for step in job.get("steps", [])]


def parsed_uses(workflow: dict) -> list:
    found = []
    for job in workflow["jobs"].values():
        found += [job["uses"]] if "uses" in job else []
        found += [step["uses"] for step in job.get("steps", []) if "uses" in step]
    return found


def ancestors(jobs: dict, name: str) -> set:
    needs = jobs[name].get("needs", [])
    direct = {needs} if isinstance(needs, str) else set(needs)
    return direct.union(*(ancestors(jobs, parent) for parent in direct))


def grants_id_token(permissions) -> bool:
    if isinstance(permissions, str):
        return permissions == "write-all"
    return (permissions or {}).get("id-token") == "write"


def step_index(job: dict, predicate) -> int:
    matches = [index for index, step in enumerate(job["steps"]) if predicate(step)]
    assert len(matches) == 1, matches
    return matches[0]


def uploads_sarif(step: dict) -> bool:
    return step.get("uses", "").startswith(UPLOAD_SARIF)
