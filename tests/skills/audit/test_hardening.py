import json
import os
import shutil

import pytest

from quality.agent.ledger import digest
from tests.skills.audit.support import (
    HIGH,
    SEEDED,
    SPENT,
    audited,
    ledger,
    needs_node,
    record,
    rejected_seed_audit,
    seed_print,
)
from tests.unit.stubs import install_stub


@needs_node
@pytest.mark.parametrize("carried", ["link", "copy"])
def test_an_earlier_run_never_attests_a_later_tree(target, carried):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    first = audited(target, [record("confirmed", "audit:echo", "low")], ledger(["app.py"]))
    assert first.returncode == 0, first.stderr
    earlier = target.out / f"run-{json.loads(first.stdout)['tree']}"
    target.commit({"app.py": f"print(2)\n{SEEDED}\n"})
    tree = json.loads(target.prepare().stdout)["tree"]
    later = target.out / f"run-{tree}"
    shutil.rmtree(later, ignore_errors=True)
    if carried == "link":
        later.symlink_to(earlier)
    else:
        shutil.copytree(earlier, later)
    result = target.attest(SPENT)
    assert result.returncode == 2
    assert not (target.out / f"attestation-{tree}.json").exists()


@needs_node
@pytest.mark.parametrize(
    ("planted", "message"),
    [({"invocations": 99}, "exceed the budget of"), ({"tokens": -1}, "no whole numbers"), ({"reviewed_by": "operator"}, "disagrees")],
    ids=["over-budget", "negative-counter", "foreign-key"],
)
def test_reuse_runs_the_counter_gates_attest_runs(target, planted, message):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = audited(target, [record("confirmed", "audit:echo", "low")], ledger(["app.py"]))
    assert result.returncode == 0, result.stderr
    document = json.loads(result.stdout)
    (target.out / f"attestation-{document['tree']}.json").write_text(json.dumps(document | planted), encoding="utf-8")
    again = target.prepare()
    assert again.returncode == 2
    assert message in again.stderr


@needs_node
def test_a_refused_reuse_leaves_no_earlier_accept_command(target):
    document, commands = rejected_seed_audit(target)
    assert commands.read_text(encoding="utf-8")
    (target.out / f"attestation-{document['tree']}.json").write_text(json.dumps(document | {"verdict": "blocked"}), encoding="utf-8")
    refused = target.prepare(findings=[HIGH])
    assert refused.returncode == 2
    assert commands.read_text(encoding="utf-8") == ""


@needs_node
def test_a_node_in_the_repository_never_checks_an_audit(target, monkeypatch):
    mark = target.home / "ran"
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    (target.repo / ".git" / "info" / "exclude").write_text("/node\n/node.stub/\n", encoding="utf-8")
    install_stub(target.repo, "node", "shell/tool.sh", {"touch": mark})
    monkeypatch.chdir(target.repo)
    target.env["PATH"] = f".:{target.env['PATH']}"
    result = audited(target, [record("confirmed", "audit:echo", "low")], ledger(["app.py"]))
    assert (result.returncode, mark.exists()) == (0, False), result.stderr


def malformed_attestation(target):
    [stored] = target.out.glob("attestation-*.json")
    stored.write_text("{", encoding="utf-8")
    return target.prepare(findings=[HIGH])


def failed_seed_check(target):
    return target.attest(SPENT, findings=[HIGH | {"line": 1}])


def refused_attestation_write(target):
    [stored] = target.out.glob("attestation-*.json")
    os.link(stored, target.out.parent / "second-link.json")
    return target.attest(SPENT, findings=[HIGH])


@needs_node
@pytest.mark.parametrize("refusal", [malformed_attestation, failed_seed_check, refused_attestation_write], ids=["malformed-attestation", "seed-check", "late-write"])
def test_every_refused_reuse_or_attest_empties_the_accept_commands(target, refusal):
    _document, commands = rejected_seed_audit(target)
    assert commands.read_text(encoding="utf-8")
    refused = refusal(target)
    assert refused.returncode == 2, refused.stderr
    assert commands.read_text(encoding="utf-8") == ""


def assert_plans_the_audit(target, *options):
    result = target.prepare(*options)
    assert result.returncode == 0, result.stderr
    assert "verdict" not in json.loads(result.stdout)


@pytest.mark.parametrize("image", ["Dockerfile.png", "requirements-graph.png"])
def test_an_image_named_like_a_build_input_never_stops_the_plan(target, image):
    (target.repo / "docs").mkdir()
    (target.repo / "docs" / image).write_bytes(b"\x89PNG\r\n\x1a\n\x00\xff")
    target.commit({"app.py": "print(2)\n"})
    assert_plans_the_audit(target)


@pytest.mark.parametrize("changed", ["app.py", "docs/guide.md"], ids=["code", "docs"])
def test_an_unreadable_build_file_candidate_plans_the_full_audit(target, changed):
    (target.repo / "assets").mkdir()
    (target.repo / "assets" / "Dockerfile.bin").write_bytes(b"\xff\xfe\x00COPY")
    target.commit({"docs/guide.md": "one\n"})
    target.commit({changed: "two\n"})
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")


@pytest.mark.parametrize(
    ("referrer", "text", "doc"),
    [
        ("tox.ini", "[testenv]\ndeps = -r{toxinidir}/docs/pins.txt\n", "docs/pins.txt"),
        (".github/workflows/ci.yml", "jobs:\n  t:\n    steps:\n      - run: pip install -r docs/deps.txt\n", "docs/deps.txt"),
        ("Dockerfile", "FROM python:3\nCOPY docs/ /srv/docs/\n", "docs/guide.md"),
        ("pyproject.toml", '[tool.setuptools.dynamic]\ndependencies = {file = ["docs/deps.txt"]}\n', "docs/deps.txt"),
    ],
    ids=["tox", "ci-pip", "dockerfile-copy", "setuptools-dynamic"],
)
def test_a_document_a_build_file_pulls_in_is_never_docs(target, referrer, text, doc):
    target.commit({referrer: text, doc: "one\n"})
    target.commit({doc: "two\n"})
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")


@pytest.mark.parametrize("attributes", [None, "app.py binary\n", "app.py -diff\n"], ids=["plain", "binary", "no-diff"])
def test_a_document_the_code_reads_at_run_time_is_never_docs(target, attributes):
    files = {"app.py": "print(open('docs/banner.txt').read())\n", "docs/banner.txt": "hello\n"}
    target.commit(files if attributes is None else {**files, ".gitattributes": attributes})
    target.commit({"docs/banner.txt": "changed\n"})
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")


@pytest.mark.parametrize(
    ("referrer", "text", "doc"),
    [
        ("AGENTS.md", "Agents MUST read every file under docs/contributing/ before any change.\n", "docs/contributing/new.md"),
        ("scripts/collect.py", "import glob\nprint(glob.glob('**/*.txt', recursive=True))\n", "docs/other.txt"),
        ("scripts/collect.py", "import glob\nprint(glob.glob('**/[!x]*.txt', recursive=True))\n", "docs/other.txt"),
        ("scripts/collect.py", "from pathlib import Path\nprint(list(Path('.').rglob('*')))\n", "docs/other.txt"),
        ("scripts/collect.py", "import glob\nprint(glob.glob('**/**/README*.md', recursive=True))\n", "README.md"),
        ("scripts/collect.py", "import glob\nprint(glob.glob('**/[α].txt', recursive=True))\n", "docs/α.txt"),
        ("scripts/collect.py", "import glob\nprint(glob.glob('*/**/banner*.txt', recursive=True))\n", "docs/banner.txt"),
        ("scripts/collect.py", "import glob\nprint(glob.glob('**/*[ ]*.txt', recursive=True))\n", "docs/user guide.txt"),
        ("scripts/collect.py", "import glob\nprint(glob.glob(\"**/['a].txt\", recursive=True))\n", "docs/a.txt"),
        ("scripts/collect.sh", "sh -c 'cat */*.txt'\n", "docs/other.txt"),
        ("scripts/collect.js", "glob('**/*.{md,txt}')\n", "docs/other.txt"),
        ("scripts/collect.sh", "cat {README,NEWS}.md\n", "README.md"),
        ("scripts/collect.sh", "cat {src,*/*.{md,txt}}\n", "docs/other.txt"),
        ("scripts/collect.sh", "cat do{c,x}s/part{1,2}.md\n", "docs/part2.md"),
        ("scripts/collect.sh", "cat {" + "x," * 64 + "README}.md\n", "README.md"),
        ("scripts/collect.sh", "cat {" + "x.md," * 64 + "{README,x}.md}\n", "README.md"),
        ("scripts/collect.sh", "cat {" + "x" * 4096 + ",README}.md\n", "README.md"),
        ("scripts/collect.sh", "cat do{c,x}s/" + "{a,a}" * 65 + ".md\n", f"docs/{'a' * 65}.md"),
        ("scripts/collect.py", "import glob\nprint(glob.glob('**/[{,}].txt', recursive=True))\n", "docs/{.txt"),
        ("scripts/collect.sh", "cat do{c,x}s/[{!," + "x" * 4096 + "}a].md\n", "docs/b.md"),
        ("scripts/collect.sh", "cat do[a{-d," + "x" * 4096 + "}]s/*.md\n", "docs/b.md"),
    ],
    ids=[
        "agent-instruction-binds-folder",
        "script-globs-suffix",
        "negated-class",
        "quoted-wildcard-only",
        "repeated-globstar",
        "unicode-class",
        "internal-globstar",
        "space-class",
        "other-quote-class",
        "glob-inside-quoted-command",
        "choice-of-suffixes",
        "choice-of-names",
        "nested-choice",
        "choice-of-numbers",
        "many-choices",
        "many-choices-of-whole-names",
        "long-choice",
        "choice-after-choice",
        "braces-in-a-class",
        "class-that-ends-after-a-long-choice",
        "class-that-starts-before-a-long-choice",
    ],
)
def test_a_document_a_folder_or_glob_reference_reaches_is_never_docs(target, referrer, text, doc):
    target.commit({referrer: text})
    target.commit({doc: "new\n"})
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")


@pytest.mark.parametrize("text", ["re.compile(r'[A-Za-z]{1,3}-[a-z]{2,}')\n", "print('{name} [a-z]')\n", "from x import {a,b}\n", "x = 'x" + "{a,b}" * 40 + "'\n", "x = 'x" + "{a,aa}" * 40 + "'\n"], ids=["count", "placeholder", "import", "too-many", "alike"])
def test_braces_that_choose_no_file_name_leave_a_document_a_document(target, text):
    target.commit({"scripts/check.py": text})
    target.commit({"README.md": "# app\n\nMore.\n"})
    assert json.loads(target.prepare("--range", "HEAD~1..HEAD").stdout)["verdict"] == "skipped: docs-only"


@pytest.mark.parametrize("setting", ["grep.lineNumber", "grep.column"])
def test_a_glob_reference_reaches_its_document_whatever_the_grep_config(target, setting):
    target.git("config", setting, "true")
    target.commit({"scripts/collect.py": "import glob\nprint(glob.glob('**/*.txt', recursive=True))\n"})
    target.commit({"docs/other.txt": "new\n"})
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")


@pytest.mark.parametrize(
    ("files", "doc"),
    [
        ({"AGENTS.md": "Read CONTRIBUTING.md first.\n", "CONTRIBUTING.md": "Read every file under documentation/style/.\n"}, "documentation/style/x.md"),
        ({"AGENTS.md": "Read CONTRIBUTING.md first.\n", "CONTRIBUTING.md": "Look at every banner*.png first.\n"}, "banner.png"),
        ({"scripts/collect.py": "print(open('CONTRIBUTING.md').read())\n", "README.md": "See CONTRIBUTING.md.\n", "CONTRIBUTING.md": "Read every file under documentation/style/.\n"}, "documentation/style/x.md"),
        ({"scripts/collect.py": "import glob\nprint(glob.glob('*ONTRIB*.md'))\n", "CONTRIBUTING.md": "Read every file under documentation/style/.\n"}, "documentation/style/x.md"),
    ],
    ids=["named-chain", "globbed-chain", "chain-bound-by-code","chain-document-a-script-globs"],
)
def test_a_document_an_instruction_reaches_through_a_documentation_chain_is_never_docs(target, files, doc):
    target.commit(files)
    target.commit({doc: "new\n"})
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")


@pytest.mark.parametrize(
    ("links", "doc"),
    [
        ({"CLAUDE.md": "README.md"}, "README.md"),
        ({"skills/style": "../documentation/style"}, "documentation/style/x.md"),
        ({"CLAUDE.md": "docs/start.md", "docs/start.md": "../README.md"}, "README.md"),
        ({"skills/style": "../documentation", "documentation/more.md": "../README.md"}, "README.md"),
        ({"CLAUDE.md": "now/../start.md", "now": "docs/v2"}, "docs/start.md"),
        ({"CLAUDE.md": "../repo/README.md"}, "README.md"),
    ],
    ids=["instruction", "folder", "chain", "link-in-a-linked-folder", "above-a-linked-folder", "out-and-in-again"],
)
def test_a_document_a_link_leads_to_is_never_docs(target, links, doc):
    target.commit({doc: "old\n"})
    for name, to in links.items():
        (target.repo / name).parent.mkdir(parents=True, exist_ok=True)
        (target.repo / name).symlink_to(to)
    target.commit({"app.py": "print(2)\n"})
    target.commit({doc: "new\n"})
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")


@pytest.mark.parametrize(
    ("files", "doc"),
    [
        ({"scripts/collect.py": "print(2 * 3)\n"}, "documentation/style/x.md"),
        ({"CONTRIBUTING.md": "Read every file under documentation/style/.\n", "README.md": "See CONTRIBUTING.md.\n"}, "documentation/style/x.md"),
        ({"CONTRIBUTING.md": "Look at every banner*.png first.\n"}, "banner.png"),
    ],
    ids=["unrelated-code", "documentation-chain-nothing-binds", "documentation-glob-nothing-binds"],
)
def test_a_document_nothing_reaches_stays_docs_only(target, files, doc):
    (target.repo / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\xff")
    (target.repo / "icon.png").symlink_to("logo.png")
    target.commit(files)
    target.commit({doc: "new\n"})
    result = target.prepare("--range", "HEAD~1..HEAD")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["verdict"] == "skipped: docs-only"


def test_a_medusa_report_of_another_tree_is_refused(target):
    target.commit({"app.py": f"print(1)\n{SEEDED}\n"})
    result = target.prepare(findings=[HIGH | {"line": 1}])
    assert result.returncode == 2
    assert f"was not taken at {target.git('rev-parse', 'HEAD').strip()}" in result.stderr


def test_a_seed_on_a_line_that_is_no_valid_utf8_is_kept(target):
    (target.repo / "app.py").write_bytes(b"print(1)\ntoken = '\xff'\n")
    target.git("add", "-A")
    target.git("commit", "-q", "-m", "latin")
    seed = HIGH | {"sha1": digest("token = '�'")}
    result = target.prepare(findings=[seed])
    assert result.returncode == 0, result.stderr
    assert [item["fingerprint"] for item in json.loads(result.stdout)["seeds"]] == [seed_print(seed)]


@pytest.mark.parametrize("unsigned", [(), ("-a", "-m", "v1.1.0")], ids=["lightweight", "annotated"])
def test_an_unsigned_tag_never_starts_the_range(target, unsigned):
    target.commit({"app.py": "print(2)\n"})
    target.git("tag", *unsigned, "v1.1.0")
    target.commit({"lib.py": "x = 1\n"})
    plan = json.loads(target.prepare().stdout)
    assert plan["range"] == f"{target.git('rev-parse', 'refs/tags/v1.0.0^{commit}').strip()}..HEAD"


@pytest.mark.parametrize("option", ["--output=stolen..HEAD", "v1.0.0..--output=stolen"], ids=["start", "end"])
def test_a_range_end_shaped_like_an_option_is_refused(target, option):
    target.commit({"app.py": f"print(2)\n{SEEDED}\n"})
    result = target.prepare(f"--range={option}")
    assert result.returncode == 2
    assert "--range wants" in result.stderr
    assert not (target.repo / "stolen").exists()
