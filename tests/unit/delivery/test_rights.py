import time

import pytest
import yaml

from quality import QualityError, __version__
from quality.adapters.builtin import run_builtin
from quality.generic.delivery import rights
from tests.unit.deep.support import binding, bound_of, snapshot_of
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

RULE = "coding.workflow-caller-rights"
FOLDER = ".github/workflows"
CALLER = f"{FOLDER}/caller.yml"
CALLED = f"{FOLDER}/called.yml"
SHARED = binding(RULE, "builtin").settings["shared"]
RIGHTS = binding(RULE, "builtin").settings["rights"]
UNSURE = binding(RULE, "builtin").settings["unsure"]
COMMIT = "0" * 40
SECONDS = 5


def written(uses: str, workflow, job) -> str:
    """
    Args:
        uses: What the one job of the workflow calls, or "" for steps.
        workflow: Its `permissions`, or None.
        job: Those of the job, or None.

    Returns:
        The workflow.
    """
    body = {"uses": uses} if uses else {"runs-on": "ubuntu-24.04", "steps": []}
    root = {"on": "workflow_call", "jobs": {"call" if uses else "work": body}}
    root |= {} if workflow is None else {"permissions": workflow}
    body |= {} if job is None else {"permissions": job}
    return yaml.safe_dump(root)


def found(root, files: dict, changed: list) -> list:
    item = bound_of(RULE, "builtin", dict.fromkeys(changed, "workflow"))
    return run_builtin(item, snapshot_of(root, files), {})


def paths(root, files: dict) -> list:
    return [hit.path for hit in found(root, files, list(files))]


def local(name: str) -> str:
    return f"./{FOLDER}/{name}.yml"


READ, WRITE = {"contents": "read"}, {"contents": "write"}
PAIRS = {
    "the job counts, not the workflow": ((WRITE, READ), (READ, WRITE), (None, WRITE)),
    "the workflow counts without the job": ((READ, None), (WRITE, None), (WRITE, None)),
    "an empty map gives nothing": ((WRITE, {}), (WRITE, None), (None, READ)),
    "read-all gives read": ((None, "read-all"), (None, "write-all"), (None, WRITE)),
    "read-all is enough to read": ((None, READ), (None, "read-all"), (None, "read-all")),
    "write-all asks for every write": ((None, "read-all"), (None, "write-all"), (None, "write-all")),
    "write includes read": ((None, {"contents": "none"}), (None, WRITE), (None, READ)),
    "a right that is not named is none": ((None, {"actions": "write"}), (None, {"actions": "read", "contents": "read"}), (None, READ)),
    "nothing stated is not judged": ((None, {}), (None, None), (None, WRITE)),
    "an empty value states nothing": ((None, {}), (None, ""), (None, WRITE)),
    "an empty value on the job leaves the workflow's": ((READ, ""), (WRITE, ""), (None, WRITE)),
    "the called workflow asks on its own level": ((None, READ), (None, WRITE), (WRITE, READ)),
    "a called job without a right of its own asks for those of its workflow": ((None, READ), (None, WRITE), (WRITE, None)),
    "a called workflow that states nothing asks for nothing": ((None, {}), (None, {}), (None, None)),
    "a token is written, not read": ((None, "read-all"), (None, {"id-token": "write"}), (None, {"id-token": "write"})),
    "models end at read": ((None, {}), (None, "read-all"), (None, {"models": "write"})),
    "a right GitHub does not know is not judged": ((None, {}), (None, READ), (None, {"wages": "write"})),
}
PAIRS["every right named at its highest is as much as write-all"] = (
    (None, {right: levels[0] for right, levels in RIGHTS.items()}),
    (None, {right: levels[-1] for right, levels in RIGHTS.items()}),
    (None, "write-all"),
)
SILENT = {"a called workflow that states nothing asks for nothing", "a right GitHub does not know is not judged"}


@pytest.mark.parametrize("name", PAIRS)
def test_a_caller_is_reported_for_each_line_github_documents(tmp_path, name):
    short, enough, asked = PAIRS[name]
    called = written("", *asked)
    files = [{CALLER: written(local("called"), *given), CALLED: called} for given in (short, enough)]
    assert paths(tmp_path / "short", files[0]) == ([] if name in SILENT else [CALLER])
    assert paths(tmp_path / "enough", files[1]) == []


def chain(length: int, given, asked: dict) -> dict:
    """
    Args:
        length: Workflows below the caller, each calling the next.
        given: `permissions` of the calling job.
        asked: Those of the last job.

    Returns:
        The files, whose jobs in between state nothing.
    """
    names = [f"w{index}" for index in range(length)]
    middle = {f"{FOLDER}/{name}.yml": written(local(after), None, None) for name, after in zip(names, names[1:], strict=False)}
    return {CALLER: written(local(names[0]), None, given), **middle, f"{FOLDER}/{names[-1]}.yml": written("", None, asked)}


@pytest.mark.parametrize(("length", "reported"), [(1, True), (2, True), (9, True), (10, False)])
def test_calls_of_calls_are_followed_as_deep_as_github_allows(tmp_path, length, reported):
    assert paths(tmp_path / "short", chain(length, READ, WRITE)) == ([CALLER] if reported else [])
    assert paths(tmp_path / "enough", chain(length, WRITE, WRITE)) == []


def test_a_job_in_the_middle_that_states_rights_is_the_one_reported(tmp_path):
    files = chain(3, READ, WRITE)
    middle = f"{FOLDER}/w1.yml"
    files[middle] = written(local("w2"), None, READ)
    assert paths(tmp_path, files) == [middle]


def test_a_circle_ends(tmp_path):
    files = {
        CALLER: written(local("one"), None, READ),
        f"{FOLDER}/one.yml": written(local("two"), None, None),
        f"{FOLDER}/two.yml": written(local("one"), WRITE, READ),
        f"{FOLDER}/self.yml": written(local("self"), None, None),
    }
    assert paths(tmp_path, files) == [CALLER, f"{FOLDER}/two.yml"]


@pytest.mark.parametrize("changed", [CALLER, f"{FOLDER}/w0.yml", f"{FOLDER}/w1.yml"])
def test_a_change_anywhere_in_the_chain_reports_the_caller(tmp_path, changed):
    files = {**chain(2, READ, WRITE), f"{FOLDER}/other.yml": written("", None, None)}
    assert [hit.path for hit in found(tmp_path / "part", files, [changed])] == [CALLER]
    assert found(tmp_path / "other", files, [f"{FOLDER}/other.yml"]) == []


@pytest.mark.parametrize(
    ("uses", "reported"),
    [
        (f"$/{CALLED}", True),
        (f"./{FOLDER}/long.yaml", True),
        (f"./{FOLDER}/gone.yml", False),
        (f"./{FOLDER}/sub/called.yml", False),
        (f"{SHARED}@{COMMIT}", True),
        (f"{SHARED.replace('infinito', 'Infinito')}@main", True),
        (f"{SHARED}@v{__version__}", True),
        (f"{SHARED}@v99.0.0", True),
        (f"{SHARED}@v1.5.0", False),
        (f"{SHARED}@v1.5", False),
        (f"{SHARED.replace('quality.yml', 'tool.yml')}@{COMMIT}", False),
        (f"other/{SHARED.partition('/')[2]}@{COMMIT}", False),
        (f"other/name/{CALLED}@main", False),
    ],
)
def test_only_calls_whose_rights_are_known_are_judged(tmp_path, uses, reported):
    called = written("", None, WRITE)
    files = {CALLER: written(uses, None, READ), CALLED: called, f"{FOLDER}/long.yaml": called}
    assert paths(tmp_path, files) == ([CALLER] if reported else [])


@pytest.mark.parametrize(
    ("comment", "reported"),
    [
        (f" # v{__version__}", True),
        (" # v1.5.0", False),
        ("  #1.5.0 of quality", False),
        (" # tag=v1.5.0", False),
        (" # quality v1.5.0, 2026-06-01", False),
        (" # quality@V1.5.0.", False),
        (" # was v1.5.0, now newer", True),
        (" # before: # v1.5.0", True),
        (" # nocheck: coding.long-line -- actionlint 1.7.12 wants it", True),
        (" # v1.5", False),
        (f" # v{__version__.rpartition('.')[0]}", True),
        (" # v1.5.0.1", True),
        (" # rev1.5.0", True),
        ("", True),
    ],
)
@pytest.mark.parametrize("quote", ["", '"', "'"])
def test_a_comment_behind_a_commit_names_the_pinned_version(tmp_path, comment, reported, quote):
    text = f"on: push\njobs:\n  call:\n    permissions: {{contents: read}}\n    uses: {quote}{SHARED}@{COMMIT}{quote}{comment}\n"
    assert [hit.line for hit in found(tmp_path, {CALLER: text}, [CALLER])] == ([5] if reported else [])


@pytest.mark.parametrize("ref", ["main", "v1", COMMIT[1:], f"{COMMIT}0"])
def test_a_comment_behind_anything_but_a_commit_names_no_version(tmp_path, ref):
    text = f"on: push\njobs:\n  call:\n    permissions: {{contents: read}}\n    uses: {SHARED}@{ref} # v1.5.0\n"
    assert paths(tmp_path, {CALLER: text}) == [CALLER]


def test_the_shared_workflow_is_judged_with_the_rights_its_own_file_asks_for(tmp_path):
    root = yaml.safe_load(rights.shipped(SHARED))
    asked = {right: level for job in root["jobs"].values() for right, level in job["permissions"].items()}
    uses = f"{SHARED}@{COMMIT}"
    assert paths(tmp_path / "enough", {CALLER: written(uses, None, asked)}) == []
    for right in asked:
        short = {name: level for name, level in asked.items() if name != right}
        hit = found(tmp_path / right, {CALLER: written(uses, None, short)}, [CALLER])[0]
        assert f"asks for {right}: {asked[right]};" in hit.message


@pytest.mark.parametrize(("pinned", "reported"), [("v1.8.0", False), ("v1.9.0", True), ("v1.10.0", True)])
def test_a_version_in_development_is_compared_by_its_numbers(tmp_path, monkeypatch, pinned, reported):
    monkeypatch.setattr(rights, "__version__", "1.9.0.dev1")
    assert paths(tmp_path, {CALLER: written(f"{SHARED}@{pinned}", None, READ)}) == ([CALLER] if reported else [])


def test_a_package_without_the_shared_workflow_stops_the_check():
    with pytest.raises(QualityError, match="the package holds no lost.yml"):
        rights.shipped(f"infinito-nexus/quality/{FOLDER}/lost.yml")


@pytest.mark.parametrize(
    ("workflow", "job", "asked"),
    [
        (READ, None, {"packages": "write"}),
        (None, READ, {"packages": "write", "contents": "write"}),
        (None, {}, {"id-token": "write", "contents": "read"}),
        (None, "read-all", {"security-events": "write"}),
        (None, READ, "read-all"),
        (None, READ, "write-all"),
        (None, WRITE, "read-all"),
        (None, {"id-token": "write"}, "read-all"),
        (None, "read-all", {"id-token": "write"}),
    ],
)
def test_the_lines_of_the_note_end_the_finding(tmp_path, workflow, job, asked):
    called = written("", None, asked)
    files = {CALLER: written(local("called"), workflow, job), CALLED: called}
    head, *lines = rights.rights_note(found(tmp_path / "before", files, [CALLER])[0])
    assert head.startswith(f"{RULE}: {CALLER}:")
    assert f"job call gives too few rights: job work of {CALLED} asks for " in head
    shown = yaml.safe_load("\n".join(lines))["permissions"]
    kept = {} if job == "read-all" else dict(READ if job is None else job)
    assert isinstance(shown, str) or {*kept, *({} if isinstance(asked, str) else asked)} <= set(shown)
    files[CALLER] = written(local("called"), workflow, shown)
    assert paths(tmp_path / "after", files) == []


def shown(root, job, asked) -> dict | str:
    files = {CALLER: written(local("called"), None, job), CALLED: written("", None, asked)}
    return yaml.safe_load("\n".join(rights.rights_note(found(root, files, [CALLER])[0])[1:]))["permissions"]


def test_the_note_gives_no_more_than_github_lets_a_job_write(tmp_path):
    asked = shown(tmp_path / "asked", WRITE, "read-all")
    assert (asked["id-token"], asked["contents"], asked["actions"]) == ("write", "write", "read")
    assert not set(UNSURE) & set(asked)
    message = found(tmp_path / "why", {CALLER: written(local("called"), None, WRITE), CALLED: written("", None, "read-all")}, [CALLER])[0].message
    assert "discussions: read, id-token: read (only write covers it), issues: read," in message
    assert "id-token" not in shown(tmp_path / "unasked", "read-all", {"packages": "write"})
    assert set(shown(tmp_path / "none", "read-all", {"checks": "write", "id-token": "none"})) & {"checks", "id-token"} == {"checks"}
    assert shown(tmp_path / "short", READ, "read-all") == "read-all"
    assert shown(tmp_path / "two", READ, {"packages": "read"}) == {"contents": "read", "packages": "read"}


@pytest.mark.parametrize("shorthand", ["read-all", "write-all"])
def test_a_shorthand_asks_only_for_rights_github_is_known_to_compare(tmp_path, shorthand):
    known = {right: levels[-1] for right, levels in RIGHTS.items() if right not in UNSURE}
    assert paths(tmp_path / "enough", {CALLER: written(local("called"), None, known), CALLED: written("", None, shorthand)}) == []
    for right in UNSURE:
        files = {CALLER: written(local("called"), None, known), CALLED: written("", None, {right: RIGHTS[right][-1]})}
        assert paths(tmp_path / right, files) == [CALLER]
        assert paths(tmp_path / f"{right}-all", files | {CALLER: written(local("called"), None, "write-all")}) == []


def test_the_workflow_level_is_named_where_no_job_asks_for_the_right(tmp_path):
    files = {CALLER: written(local("called"), None, READ), CALLED: written("", {"checks": "write"}, READ)}
    assert f"the workflow level of {CALLED} asks for checks: write;" in found(tmp_path, files, [CALLER])[0].message


def test_a_job_that_asks_is_named_before_the_workflow_level(tmp_path):
    files = {CALLER: written(local("called"), None, READ), CALLED: written("", {"checks": "write"}, {"checks": "write"})}
    assert f"job work of {CALLED} asks for checks: write;" in found(tmp_path, files, [CALLER])[0].message


@pytest.mark.parametrize("job_id", ["a b", "1a", "a.b", "__a", "a" * 100, "a\\n::error::x"])
def test_a_job_id_github_refuses_is_never_read(tmp_path, job_id):
    text = f'on: push\njobs:\n  "{job_id}":\n    permissions: {{contents: read}}\n    uses: {local("called")}\n'
    assert paths(tmp_path / "caller", {CALLER: text, CALLED: written("", None, WRITE)}) == []
    asking = f'on: workflow_call\njobs:\n  "{job_id}":\n    permissions: {{contents: write}}\n'
    assert paths(tmp_path / "called", {CALLER: written(local("called"), None, READ), CALLED: asking}) == []


@pytest.mark.parametrize(
    "text",
    ["", "[]", "jobs: []", "jobs: {a: 1, b: {uses: [1]}}", "a: b: c", f"{written('', None, WRITE)}---\n{{}}\n", "permissions: [contents]\njobs: {a: {}}"],
)
def test_a_file_that_is_no_workflow_is_passed_over(tmp_path, text):
    assert paths(tmp_path, {CALLER: written(local("called"), None, READ), CALLED: text}) == []


@pytest.mark.parametrize("lines", ["    steps:\n      - run: |\n          \techo\n", "    steps: []  # \N{LATIN SMALL LETTER E WITH ACUTE}\n"])
@pytest.mark.parametrize("encoding", ["utf-8", "latin-1"])
def test_a_workflow_with_unusual_text_is_read(tmp_path, lines, encoding):
    rule = f"# {'-' * 100}\non: workflow_call\njobs:\n  work:\n    permissions: {{contents: write}}\n"
    files = {CALLER: written(local("called"), None, READ), CALLED: ""}
    snapshot = snapshot_of(tmp_path, files)
    (tmp_path / CALLED).write_bytes((rule + lines).encode(encoding))
    assert [hit.path for hit in run_builtin(bound_of(RULE, "builtin", {CALLER: "workflow"}), snapshot, {})] == [CALLER]


def test_a_job_and_its_aliases_are_reported_once(tmp_path):
    job = f"{{permissions: {{contents: read}}, uses: {local('called')}}}"
    text = f"on: push\njobs:\n  first: &a {job}\n  second: *a\n  third: {job}\n"
    hits = found(tmp_path, {CALLER: text, CALLED: written("", None, WRITE)}, [CALLER])
    assert [(hit.line, hit.message.split()[1]) for hit in hits] == [(3, "first"), (5, "third")]


def test_a_link_is_no_workflow(tmp_path):
    snapshot = snapshot_of(tmp_path, {CALLER: written(local("called"), None, READ), CALLED: written("", None, WRITE)})
    item = bound_of(RULE, "builtin", {CALLER: "workflow"})
    assert len(run_builtin(item, snapshot, {})) == 1
    snapshot.links.add(CALLER)
    assert run_builtin(item, snapshot, {}) == []


def test_a_comment_behind_a_job_on_one_line_names_the_pinned_version(tmp_path):
    text = f"on: push\njobs:\n  call: {{permissions: {{contents: read}}, uses: '{SHARED}@{COMMIT}'}} # v1.5.0\n"
    assert paths(tmp_path, {CALLER: text}) == []
    assert paths(tmp_path, {CALLER: text.replace("1.5.0", __version__)}) == [CALLER]


@pytest.mark.parametrize("path", ["docs/ci.yml", f"{FOLDER}/old/ci.yml", ".github/ci.yml", f"template/{FOLDER}/ci.yml", f"{FOLDER}/ci.yml.txt"])
def test_only_files_github_reads_as_workflows_call(tmp_path, path):
    caller = written(local("called"), None, READ)
    assert paths(tmp_path, {path: caller, CALLED: written("", None, WRITE)}) == []
    assert paths(tmp_path, {CALLER: caller, CALLED: written("", None, WRITE)}) == [CALLER]


def meshed(count: int) -> dict:
    """
    Args:
        count: Workflows to write.

    Returns:
        That many workflows, each calling the ten after it, the last ones
        the first again; one of the ten calls gives rights.
    """
    files = {}
    for index in range(count):
        jobs = {f"j{step}": {"uses": local(f"w{(index + step) % count}")} for step in range(1, 11)}
        jobs["j1"]["permissions"] = READ
        jobs["work"] = {"permissions": WRITE if index % 7 == 0 else READ, "steps": []}
        files[f"{FOLDER}/w{index}.yml"] = yaml.safe_dump({"on": "workflow_call", "jobs": jobs})
    return files


def test_a_thousand_workflows_that_call_one_another_are_judged_in_time(tmp_path):
    files = meshed(1000)
    snapshot = snapshot_of(tmp_path, files)
    item = bound_of(RULE, "builtin", dict.fromkeys(files, "workflow"))
    started = time.perf_counter()
    hits = run_builtin(item, snapshot, {})
    assert time.perf_counter() - started < SECONDS
    assert len(hits) == len(files)


def sharing(count: int, permissions: str, uses: str, between: str) -> str:
    jobs = [f"a0: {{permissions: &p {{contents: read{permissions}}}, uses: &u {uses}}}", *(f"a{index}: {{permissions: *p, uses: *u}}" for index in range(1, count))]
    return f"on: push\njobs: {{{between.join(jobs)}}}\n"


def many_rights(count: int) -> str:
    return sharing(count, "".join(f", r{index}: read" for index in range(count)), local("called"), ",\n  ")


def one_line(count: int) -> str:
    return sharing(count, "", f"'{SHARED}@{COMMIT}'", ", ")


def long_name(count: int) -> str:
    return sharing(count, "", "\N{LATIN SMALL LETTER SHARP S}" * 400 * count, ",\n  ")


@pytest.mark.parametrize("shape", [many_rights, one_line, long_name])
def test_the_time_for_a_long_workflow_grows_with_its_length(shape):
    reader = rights.Reader(RIGHTS, UNSURE, SHARED)
    assert min(slowdowns(lambda text: reader.workflow(CALLER, text, dict.fromkeys(range(1, 4), f"# {'1.5 ' * (len(text) // 8)}")), 500, shape)) < SLOWDOWN_LIMIT


def test_jobs_that_share_a_long_call_hold_it_once():
    text = sharing(50, "", f"./{FOLDER}/{'w' * 1000}.yml", ",\n  ")
    calls = rights.Reader(RIGHTS, UNSURE, SHARED).workflow(CALLER, text, {}).calls
    assert (len(calls), len({id(call.target) for call in calls})) == (50, 1)
