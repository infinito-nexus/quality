import re
from itertools import pairwise
from string import Template

import pytest

from tests.unit.speed.sharding import shard
from tests.workflows.pins import commit_pinned, runs_unless_cancelled, version_commented
from tests.workflows.support import (
    CALLER_CONTEXTS,
    CONTEXT,
    COPY_CHECKOUT,
    DEFAULT_BRANCH,
    FILES,
    FINDINGS_ONLY,
    FLAKE_BUILD,
    FLAKE_RUN,
    FULL_SHA,
    NOT_SHAS,
    NOT_TOOL_NAMES,
    NOTICES_KEEP,
    NOTICES_MOVE,
    ORT_COMMANDS,
    ORT_EXCLUDES,
    ORT_PIN,
    PIN_CHECK,
    PIN_UPDATE,
    PIP,
    PR_ACTIONS,
    PR_WRITES,
    QUALITY_BIN,
    ROOT,
    SARIF_EVENTS,
    SARIF_SCAN,
    SECURITY_EVENTS,
    SHALLOW_CHECK,
    SIGNERS_FILE,
    SUITE,
    TOOL_NAMES,
    TRUSTED_REFS,
    UPDATE_SUITE,
    USES_LINE,
    WORKFLOWS,
    ancestors,
    anchored,
    as_shell,
    begins,
    cache_keys,
    cache_steps,
    calls,
    checkout_mounts,
    commands,
    contexts,
    copied,
    copies,
    docker_runs,
    every_step,
    expands,
    exported,
    fails_on_a_missing_need,
    gates,
    grants_id_token,
    handed_to,
    image_index,
    load,
    notices_only,
    omitted_inputs,
    ort_command,
    ort_pin,
    pairs,
    parsed_uses,
    reads_the_pin,
    required_pattern,
    resolved,
    run_of,
    runs_ort,
    sandboxed,
    script_of,
    starts,
    step_index,
    substituted,
    triggers,
    uploads_sarif,
    uses,
    verifier_of,
    versioned,
    volumes,
    words,
    writer_of,
)


def test_quality_is_reusable_with_typed_inputs():
    inputs = triggers(load("quality.yml"))["workflow_call"]["inputs"]
    assert {"quality-ref", "base-ref", "db-cache-key"} <= inputs.keys()
    assert inputs["quality-ref"]["required"] is False
    assert inputs["quality-ref"]["default"] == ""
    assert all(spec.get("type") in {"string", "boolean", "number"} for spec in inputs.values())


def test_quality_checks_out_full_history():
    steps = load("quality.yml")["jobs"]["check"]["steps"]
    checkouts = [step for step in steps if step.get("uses", "").startswith("actions/checkout@")]
    assert checkouts
    assert all(step.get("with", {}).get("fetch-depth") == 0 for step in checkouts)


def test_no_workflow_installs_with_pip():
    assert not any(PIP.search(path.read_text(encoding="utf-8")) for path in WORKFLOWS.glob("*.yml"))
    called = [path for folder in ("quality", "release", "ort") for path in (WORKFLOWS.parent / folder).glob("*.sh")]
    assert called
    assert not any(PIP.search(path.read_text(encoding="utf-8")) for path in called)


def test_every_quality_ref_is_a_trusted_commit_checked_before_use():
    steps = [step for step in every_step() if "QUALITY_REF" in step.get("env", {})]
    assert steps
    for step in steps:
        references = contexts(step["env"]["QUALITY_REF"])
        assert references and references <= TRUSTED_REFS, references
        pattern = required_pattern(commands(run_of(step))[0], "QUALITY_REF")
        assert anchored(pattern) and re.search(pattern, FULL_SHA), pattern
        assert [ref for ref in NOT_SHAS if re.search(pattern, ref)] == [], pattern


def test_every_quality_ref_passes_its_guard_when_the_caller_omits_every_optional_input():
    found = []
    for name in FILES:
        workflow = load(name)
        known = {reference: FULL_SHA for reference in TRUSTED_REFS} | omitted_inputs(workflow)
        steps = [step for job in workflow["jobs"].values() for step in job.get("steps", []) if "QUALITY_REF" in step.get("env", {})]
        for step in steps:
            reference = resolved(step["env"]["QUALITY_REF"], known)
            found.append((name, reference, required_pattern(commands(run_of(step))[0], "QUALITY_REF")))
    assert found
    assert [(name, reference) for name, reference, pattern in found if not re.search(pattern, reference)] == []


def test_an_expression_resolves_to_its_first_non_empty_reference():
    known = {"inputs.ref": "", "job.sha": FULL_SHA}
    assert resolved("${{ inputs.ref || job.sha }}", known) == FULL_SHA
    assert resolved("${{ inputs.ref }}", known) == ""
    assert resolved("${{ format('{0}', job.sha) }}", known) == ""


def test_no_run_script_interpolates_an_expression():
    scripts = [step["run"] for step in every_step() if "run" in step]
    assert scripts
    assert [script for script in scripts if "${{" in script] == []


def test_quality_keys_the_database_cache_by_the_resolved_ref():
    job = load("quality.yml")["jobs"]["check"]
    install_at = step_index(job, lambda step: calls(run_of(step), *words(FLAKE_BUILD)))
    install = job["steps"][install_at]
    caches = cache_steps(job)
    assert caches and all(install_at < at and "key" in job["steps"][at]["with"] for at in caches)
    outputs = exported(run_of(install), "$GITHUB_OUTPUT")
    resolved = {f"steps.{install['id']}.outputs.{name}" for name, value in outputs.items() if expands(value, "QUALITY_REF")}
    assert resolved and all(contexts(key) & resolved and not contexts(key) & TRUSTED_REFS for key in cache_keys(job))


def test_tool_runs_the_named_package_of_its_own_flake():
    workflow = load("tool.yml")
    inputs = triggers(workflow)["workflow_call"]["inputs"]
    assert inputs and all(spec["required"] for spec in inputs.values())
    assert all("permissions" not in job for job in workflow["jobs"].values())
    job = workflow["jobs"]["run"]
    run = job["steps"][step_index(job, lambda step: calls(run_of(step), *words(FLAKE_RUN)))]
    assert [name for name in inputs if contexts(run["env"].get(name.upper(), "")) != {f"inputs.{name}"}] == []
    assert commands(run_of(run))[-1] == words(FLAKE_RUN)
    references = contexts(run["env"]["QUALITY_REF"])
    assert references and references <= TRUSTED_REFS
    assert [reference for reference in references if re.match(r"[a-z_]+", reference)[0] in CALLER_CONTEXTS] == []


def test_tool_refuses_every_name_but_a_flake_package_before_it_runs():
    job = load("tool.yml")["jobs"]["run"]
    found = commands(run_of(job["steps"][step_index(job, lambda step: calls(run_of(step), *words(FLAKE_RUN)))]))
    [pattern] = [pattern for pattern in (required_pattern(command, "TOOL") for command in found[:-1]) if pattern]
    assert anchored(pattern), pattern
    assert [name for name in TOOL_NAMES if not re.search(pattern, name)] == []
    assert [name for name in NOT_TOOL_NAMES if re.search(pattern, name)] == []


def test_quality_fetches_the_database_before_an_offline_scan():
    job = load("quality.yml")["jobs"]["check"]
    restore = step_index(job, lambda step: step.get("uses", "").startswith("actions/cache/restore@"))
    update = step_index(job, lambda step: calls(run_of(step), QUALITY_BIN, "db", "update"))
    save = step_index(job, lambda step: step.get("uses", "").startswith("actions/cache/save@"))
    scan = step_index(job, gates)
    assert restore < update < save < scan
    assert job["steps"][restore]["with"]["key"] == job["steps"][save]["with"]["key"]
    assert sandboxed(job["steps"][scan]["run"])
    freed = step_index(job, lambda step: calls(run_of(step), "sudo", "rm", "-rf"))
    assert restore < freed < update
    assert job["steps"][freed]["if"] == job["steps"][update]["if"]
    assert "continue-on-error" not in job["steps"][scan]


def test_quality_gates_and_scans_the_whole_range():
    job = load("quality.yml")["jobs"]["check"]
    base_at = step_index(job, lambda step: starts(run_of(step), *words(SHALLOW_CHECK)))
    scan_at = step_index(job, gates)
    assert base_at < scan_at
    scan = job["steps"][scan_at]
    produced = f"steps.{job['steps'][base_at]['id']}.outputs."
    references = contexts(scan["env"]["BASE"])
    assert references and all(reference.startswith(produced) for reference in references)
    assert {value for flag, value in pairs(scan["run"]) if flag == "--base"} == {f"${key}" for key in scan["env"] if key == "BASE"}


@pytest.mark.parametrize("name", FILES)
def test_every_action_is_pinned_to_a_commit_with_its_version(name: str):
    lines = (WORKFLOWS / name).read_text(encoding="utf-8").splitlines()
    pins = [match.groups() for match in map(USES_LINE.match, lines) if match]
    assert pins
    assert len(pins) == len(parsed_uses(load(name)))
    assert [ref for ref, _ in pins if not commit_pinned(ref)] == []
    assert [ref for ref, comment in pins if not version_commented(comment)] == []


@pytest.mark.parametrize("name", FILES)
def test_top_level_permissions_are_read_only(name: str):
    permissions = load(name)["permissions"]
    assert isinstance(permissions, dict) and permissions
    assert [scope for scope, level in permissions.items() if level not in {"read", "none"}] == []


def test_quality_jobs_write_only_what_the_code_scanning_upload_needs():
    for job in load("quality.yml")["jobs"].values():
        writes = {scope for scope, level in job.get("permissions", {}).items() if level == "write"}
        assert writes <= {SECURITY_EVENTS}
        assert (SECURITY_EVENTS in writes) is any(map(uploads_sarif, job["steps"]))


def test_quality_uploads_one_full_scan_on_default_branch_pushes_and_pull_requests():
    job = load("quality.yml")["jobs"]["check"]
    scan_at = step_index(job, lambda step: calls(run_of(step), QUALITY_BIN, *words(SARIF_SCAN)))
    scan = job["steps"][scan_at]
    assert all(event in scan["if"] for event in SARIF_EVENTS)
    assert sandboxed(run_of(scan))
    assert commands(run_of(scan))[-1] == words(FINDINGS_ONLY)
    upload_at = step_index(job, uploads_sarif)
    upload = job["steps"][upload_at]
    assert f"steps.{scan['id']}.outcome == 'success'" in upload["if"]
    assert ("--sarif", as_shell(upload["with"]["sarif_file"])) in pairs(run_of(scan))
    gate = step_index(job, gates)
    assert scan_at < upload_at < gate


def test_quality_keeps_the_sarif_and_stays_green_without_code_scanning():
    job = load("quality.yml")["jobs"]["check"]
    upload = job["steps"][step_index(job, uploads_sarif)]
    assert upload["continue-on-error"] is True
    fallback = [step for step in job["steps"] if f"steps.{upload['id']}.outcome == 'failure'" in step.get("if", "")]
    notices = [step for step in fallback if notices_only(run_of(step))]
    kept = [step for step in fallback if step.get("uses", "").startswith("actions/upload-artifact@")]
    assert notices and kept
    assert len(notices) + len(kept) == len(fallback)
    assert all(step["with"]["path"] == upload["with"]["sarif_file"] for step in kept)
    assert not any(step.get("continue-on-error") for step in fallback)


@pytest.mark.parametrize(
    ("name", "holders"),
    [("ort.yml", set()), ("quality.yml", set()), ("release.yml", {"publish"}), ("tests.yml", set()), ("tool.yml", set()), ("update.yml", set())],
    ids=FILES,
)
def test_id_token_only_in_the_publish_job(name: str, holders: set):
    workflow = load(name)
    assert not grants_id_token(workflow["permissions"])
    jobs = workflow["jobs"]
    assert {job_name for job_name, job in jobs.items() if grants_id_token(job.get("permissions"))} == holders
    assert all(jobs[holder]["permissions"] == {"id-token": "write"} for holder in holders)


def test_publish_uses_trusted_publishing_behind_an_environment():
    publish = load("release.yml")["jobs"]["publish"]
    assert publish["environment"]["name"]
    assert [step for step in publish["steps"] if step.get("uses", "").startswith("pypa/gh-action-pypi-publish@")]
    assert not any("password" in step.get("with", {}) for step in publish["steps"])


def test_every_job_that_can_publish_waits_for_the_protected_environment():
    jobs = load("release.yml")["jobs"]
    protected = {name for name, job in jobs.items() if job.get("environment")}
    writers = {name for name, job in jobs.items() if "write" in (job.get("permissions") or {}).values()}
    assert protected and writers
    assert [name for name in writers if not ({name} | ancestors(jobs, name)) & protected] == []


def test_tag_signature_is_verified_before_anything_ships():
    workflow = load("release.yml")
    on = triggers(workflow)
    assert set(on) <= {"push"} and on["push"]["tags"] and set(on["push"]) <= {"tags"}
    jobs = workflow["jobs"]
    verifier = verifier_of(jobs)
    assert [name for name in jobs if name != verifier and verifier not in ancestors(jobs, name)] == []
    verify = jobs[verifier]
    assert not any(step.get("continue-on-error") for step in verify["steps"])
    assert "||" not in {word for line in script_of(verify).splitlines() for word in words(line)}


def test_the_tag_is_verified_against_the_signers_of_the_default_branch():
    jobs = load("release.yml")["jobs"]
    *_, fetch, step = jobs[verifier_of(jobs)]["steps"]
    ref, path = step["env"]["SIGNERS"].rsplit(":", 1)
    assert ROOT / path == SIGNERS_FILE and SIGNERS_FILE.is_file()
    assert ref.startswith("refs/remotes/origin/") and contexts(ref) and contexts(ref) <= {DEFAULT_BRANCH}
    gate_ref, gate_path = fetch["env"]["GATE"].rsplit(":", 1)
    assert gate_ref == ref and (ROOT / gate_path).is_file()
    fetched = words(fetch["run"])
    script = fetched[fetched.index(">") + 1]
    assert "$GATE" in fetched and script.startswith("$RUNNER_TEMP/")
    assert words(step["run"])[-1] == script


def test_image_is_gated_and_built_from_the_flake_for_every_architecture():
    image = load("release.yml")["jobs"]["image"]
    gates = CONTEXT.findall(image.get("if", ""))
    assert gates and all(gate.startswith("vars.") for gate in gates)
    found = commands(script_of(image))
    assert ["nix", "build", ".#image"] in [command[:3] for command in found]
    assert "--digestfile" in {word for command in found for word in command}
    assert len({entry["arch"] for entry in image["strategy"]["matrix"]["include"]}) > 1


def test_the_image_index_joins_the_digest_of_every_architecture():
    jobs = load("release.yml")["jobs"]
    index = jobs[image_index(jobs)]
    arches = [entry["arch"] for entry in jobs["image"]["strategy"]["matrix"]["include"]]
    read = substituted(script_of(index))
    assert [arch for arch in arches if ["cat", f"$RUNNER_TEMP/digests/{arch}"] not in read.get(arch, [])] == []
    assert [arch for arch in arches if ("--manifest", f"$IMAGE@${arch}") not in pairs(script_of(index))] == []
    producers = tuple(f"steps.{step['id']}.outputs." for step in index["steps"] if "id" in step)
    produced = contexts(index["outputs"]["digest"])
    assert produced and all(reference.startswith(producers) for reference in produced)


def test_the_release_notes_carry_the_digest_of_the_image_index():
    jobs = load("release.yml")["jobs"]
    index_job = image_index(jobs)
    digest = contexts(jobs["release"]["steps"][-1]["env"]["DIGEST"])
    assert digest and digest <= {f"needs.{index_job}.outputs.{key}" for key in jobs[index_job]["outputs"]}
    assert index_job in ancestors(jobs, "release")


def started_suites(job: dict) -> dict:
    """
    Returns:
        Each make target the jobs of the matrix start to its shards, read
        from the command with the values of that job filled in.
    """
    [step] = [step for step in job["steps"] if calls(run_of(step), "make")]
    found = {}
    for part in job["strategy"]["matrix"]["include"]:
        known = {f"matrix.{name}": value for name, value in part.items()}
        env = {name: resolved(value, known) for name, value in step["env"].items()}
        [command] = commands(Template(run_of(step)).substitute(env))
        assert fails_on_a_missing_need(command)
        *run, suite, part_of_tests, _missing_need = command
        assert run == words(SUITE)[:4]
        found.setdefault(suite, []).append(shard(part_of_tests.removeprefix("TEST_SHARD=")))
    return found


@pytest.mark.needs("make")
def test_pull_requests_and_main_run_the_suite():
    workflow = load("tests.yml")
    assert {"pull_request", "push"} <= triggers(workflow).keys()
    assert not any("permissions" in job for job in workflow["jobs"].values())
    [job] = [job for name, job in workflow["jobs"].items() if name not in versioned(workflow["jobs"]) and not job["runs-on"].startswith("macos")]
    suites = started_suites(job)
    assert set(suites) == {*words(SUITE)[4:], "test-distribution"}
    assert all(sorted(found) == [(index, len(found)) for index in range(1, len(found) + 1)] for found in suites.values())


def test_flake_lock_update_tests_the_new_pins_before_its_pull_request():
    workflow = load("update.yml")
    assert {"schedule", "workflow_dispatch"} <= triggers(workflow).keys()
    jobs = workflow["jobs"]
    [tested] = [name for name, job in jobs.items() if starts(script_of(job), *words(SUITE))]
    job = jobs[tested]
    inputs = step_index(job, lambda step: calls(run_of(step), "python3", ".github/update/inputs.py", "flake.nix"))
    kept = step_index(job, lambda step: step.get("run") == NOTICES_KEEP)
    update = step_index(job, lambda step: step.get("run") == "nix flake update")
    notices = step_index(job, lambda step: step.get("run") == NOTICES_MOVE)
    pin = step_index(job, lambda step: step.get("run") == PIN_UPDATE)
    suite = step_index(job, lambda step: step.get("run") == UPDATE_SUITE)
    handed = step_index(job, lambda step: step.get("uses", "").startswith("actions/upload-artifact@"))
    assert inputs < kept < update < notices < suite < handed == len(job["steps"]) - 1
    assert update < pin < suite
    sources = {value for flag, value in pairs(job["steps"][inputs]["run"]) if flag == "--inputs-from"}
    assert sources and all((ROOT / value).resolve() == ROOT.resolve() for value in sources)
    assert job["steps"][handed]["with"]["include-hidden-files"] is True
    assert "permissions" not in job
    assert [name for name in jobs if name != tested and tested not in ancestors(jobs, name)] == []


def test_the_update_pull_request_job_writes_only_pull_requests_through_known_actions():
    jobs = load("update.yml")["jobs"]
    job = jobs[writer_of(jobs)]
    assert {scope for scope, level in job["permissions"].items() if level == "write"} <= PR_WRITES
    assert {step["uses"].split("@")[0] for step in job["steps"] if "uses" in step} <= PR_ACTIONS


def test_the_update_pull_request_job_runs_no_tool_its_token_could_leak_to():
    jobs = load("update.yml")["jobs"]
    writer = writer_of(jobs)
    steps = jobs[writer]["steps"]
    handed = handed_to(jobs, writer)
    [fetched] = [step for step in steps if uses(step, "actions/download-artifact")]
    assert fetched["with"]["name"] == handed["with"]["name"]
    found = commands(script_of(jobs[writer]))
    assert found and [command for command in found if not copies(command, as_shell(fetched["with"]["path"]))] == []
    taken = sorted(path for command in found for path in copied(command))
    assert taken == sorted(steps[-1]["with"]["add-paths"].split(","))
    assert taken == sorted(handed["with"]["path"].split())


def test_a_copy_lands_each_fetched_file_at_its_own_path_only():
    origin = "$RUNNER_TEMP/fetched"
    assert copies(["cp", "--", f"{origin}/a.nix", f"{origin}/a.lock", "."], origin)
    assert copies(["cp", "--", f"{origin}/pins/image", "pins/image"], origin)
    assert not copies(["cp", "--", f"{origin}/a.lock", "a.nix"], origin)
    assert not copies(["cp", "--", f"{origin}/pins/image", "."], origin)


def test_ort_runs_only_on_pushes_to_one_branch():
    on = triggers(load("ort.yml"))
    assert set(on) <= {"push"} and set(on["push"]) <= {"branches"}
    [branch] = on["push"]["branches"]
    assert not set(branch) & set("*?[!")


def test_every_artifact_upload_fails_without_files():
    uploads = [step for step in every_step() if step.get("uses", "").startswith("actions/upload-artifact@")]
    assert uploads
    for step in uploads:
        assert step["with"]["if-no-files-found"] == "error", step["name"]


def test_ort_reads_its_image_from_the_digest_pin_before_any_container_runs():
    job = load("ort.yml")["jobs"]["dependency-tree"]
    assert "permissions" not in job
    assert ort_pin().parsed(ORT_PIN.read_text(encoding="utf-8"))["digest"]
    assert "ORT_IMAGE" not in job["env"]
    read = step_index(job, reads_the_pin)
    assert expands(exported(job["steps"][read]["run"], "$GITHUB_ENV")["ORT_IMAGE"], PIN_CHECK.split("=")[0])
    assert job["steps"][:read] and all(uses(step, "actions/checkout") for step in job["steps"][:read])


def test_ort_runs_every_container_from_the_pinned_image():
    job = load("ort.yml")["jobs"]["dependency-tree"]
    read = step_index(job, reads_the_pin)
    assert [command for step in job["steps"][:read] for command in docker_runs(step)] == []
    ran = [ort_command(command) for step in job["steps"][read + 1 :] for command in docker_runs(step)]
    assert ran and None not in ran
    assert ORT_COMMANDS <= set(ran)


def test_ort_uploads_the_folder_its_report_writes():
    job = load("ort.yml")["jobs"]["dependency-tree"]
    report = step_index(job, lambda step: runs_ort(step, "report"))
    upload = step_index(job, lambda step: uses(step, "actions/upload-artifact"))
    assert report < upload
    uploaded = as_shell(job["steps"][upload]["with"]["path"])
    assert uploaded in [volume.split(":")[0] for command in docker_runs(job["steps"][report]) for volume in volumes(command)]
    assert runs_unless_cancelled(job["steps"][upload]["if"])


def test_ort_analyzes_a_writable_copy_and_mounts_the_checkout_read_only():
    job = load("ort.yml")["jobs"]["dependency-tree"]
    copy = step_index(job, lambda step: starts(run_of(step), *COPY_CHECKOUT))
    analyze = step_index(job, lambda step: runs_ort(step, "analyze"))
    assert copy < analyze
    [target] = [command[-1] for command in commands(run_of(job["steps"][copy])) if begins(command, COPY_CHECKOUT)]
    assert ("--volume", f"{target}:/project") in pairs(job["steps"][analyze]["run"])
    checkout = checkout_mounts(job)
    assert checkout and all(mount[2:] == ["ro"] for mount in checkout)


def test_ort_excludes_the_exempt_paths_of_rules_legal_in_the_analyzed_copy():
    job = load("ort.yml")["jobs"]["dependency-tree"]
    excludes = words(ORT_EXCLUDES)
    copy = step_index(job, lambda step: excludes in map(words, run_of(step).splitlines()))
    analyze = step_index(job, lambda step: runs_ort(step, "analyze"))
    assert copy < analyze
    lines = [words(line) for line in run_of(job["steps"][copy]).splitlines()]
    assert lines.index(excludes) == 1 and begins(lines[0], COPY_CHECKOUT)
    assert (">", f"{lines[0][-1]}/.ort.yml") in pairwise(excludes)
    assert not any(word.startswith("--repository-configuration-file") for command in docker_runs(job["steps"][analyze]) for word in command)
