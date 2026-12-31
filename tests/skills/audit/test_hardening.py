import json
import os
import shutil
import sys
from unittest import mock

import pytest

from quality.agent.ledger import digest
from tests.skills.audit.support import (
    HIGH,
    SCRIPTS,
    SEEDED,
    SPENT,
    audited,
    ledger,
    loaded,
    needs_node,
    record,
    rejected_seed_audit,
    seed_print,
)
from tests.unit.stubs import install_stub
from tests.unit.timing import spent

LONG = 400_000
MANY = 80_000
SECONDS = 10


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
    target.env["PATH"] = f".:{target.repo}:{target.env['PATH']}"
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


@pytest.fixture
def docs(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    with mock.patch.dict(sys.modules):
        yield loaded("audit_docscope", SCRIPTS / "docscope.py")


def test_a_file_the_search_cannot_read_ends_the_audit_as_a_usage_error(docs, target):
    target.commit({"a.txt": "reads docs/a.md\n"})
    assert docs.mentioning(target.repo, "HEAD", "docs/b.md") == ["a.txt"]
    held = target.git("rev-parse", "HEAD:a.txt").strip()
    (target.repo / ".git" / "objects" / held[:2] / held[2:]).unlink()
    docs.mentioning.cache_clear()
    with pytest.raises(docs.Usage, match="unable to read"):
        docs.mentioning(target.repo, "HEAD", "docs/b.md")


@pytest.mark.parametrize(
    ("line", "doc"),
    [
        ("cat ../*.md", "README.md"),
        ("cat ../docs/*.md", "docs/a.md"),
        ("cat scripts/../*.md", "README.md"),
        ("cat $ROOT/*.md", "README.md"),
        ('cat "$ROOT"/*.md', "README.md"),
        ('cat "$(dirname "$0")"/../*.md', "README.md"),
        ('glob(f"{root}/*.md")', "README.md"),
        ("cat docs/$X/*.txt", "docs/b/c.txt"),
        ("cat docs/v{1..3}.md", "docs/v2.md"),
        ("cat {README,v{1..3}}.md", "v2.md"),
        ("cat {README,$X}.md", "README.md"),
        ('cat {"README",NEWS}.md', "README.md"),
        ("cat *.@(md|txt)", "README.md"),
        ("cat [^a]*.md", "README.md"),
        ("cat [[:alpha:]]*.md", "README.md"),
        ("git show HEAD:{README,NEWS}.md", "README.md"),
        ("FILES=*.{md,txt}:x", "README.md"),
        ("git show a^{README,x}.md", "README.md"),
        ("git show HEAD:[^a]*.md", "README.md"),
        ("git show HEAD:$DIR/{README,NEWS}.md", "README.md"),
        ("cat \udce9*.md", "\u00e9a.md"),
        ("cat \u00fcber*.md", "\u00fcbersicht.md"),
        ("cat *.$EXT", "README.md"),
        ("cat *.${EXT}", "README.md"),
        ("cat docs/*.$EXT", "docs/a.md"),
        ("Path('.').glob(f'*.{ext}')", "README.md"),
        ("cat *\\.md", "README.md"),
        ("cat *.$'md'", "README.md"),
        ("cat *.@(md|@(txt|rst))", "README.rst"),
        ("cat *@2x.png", "logo@2x.png"),
        ("git show user@*.md", "README.md"),
        ("find . -iname 'readme*' -print", "README.md"),
        ("cat [!A-Z]*.md", "readme.md"),
        ("cat docs/[!a-z]*.md", "docs/A.md"),
        ("cat ?ndex.md", "\u0130ndex.md"),
        ("cat *.$1", "README.md"),
        ("cat docs/*.${1}", "docs/a.md"),
    ],
)
def test_a_glob_reaches_its_document_however_it_is_spelled(docs, line, doc):
    assert docs.globbed(doc, frozenset(docs.globs_in(line)))


@pytest.mark.parametrize(
    "line",
    [
        "re.compile(r'[0-9a-f]{40}')",
        "print(f'{name}.md')",
        'cp "$SRC/$FILE" "$DST"',
        'f"**{title}**"',
        "for name in *; do",
        "x[i] = {a: b}",
        "[a-z]{2,3}",
        'f"{a}/../{b}"',
        "print('-' * 40, 'x')",
    ],
)
def test_a_line_that_names_no_document_reaches_none(docs, line):
    found = frozenset(docs.globs_in(line))
    assert [name for name in ("README.md", "docs/a.md", "logo.png") if docs.globbed(name, found)] == []


@pytest.mark.parametrize("start", ["", "{a,b}"], ids=["open braces", "a choice before them"])
@pytest.mark.parametrize("piece", ["{", "[", "$", "@(", "{a,", "[:a:", "../", '"', "*"])
def test_a_long_hostile_line_is_read_in_linear_time(docs, start, piece):
    line = start + piece * (LONG // len(piece))
    assert spent(lambda: docs.globs_in(line)) < SECONDS


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("scripts/collect.sh", b"cat ../*.md\n"),
        ("scripts/collect.sh", b"# \x00\ncat *.md\n"),
        ("scripts/collect.sh", b"# caf\xe9\ncat *.md\n"),
        ("scripts/collect.sh", b"cat *.md # caf\xe9\n"),
        ("scripts/a\nb.sh", b"cat *.md\n"),
        ("scripts/collect.sh\n", b"cat *.md\n"),
    ],
    ids=["above", "beside-a-nul", "beside-latin-1", "latin-1-on-the-line", "line-break-in-the-path", "line-break-at-its-end"],
)
@pytest.mark.parametrize("attributes", [None, "* binary\n"], ids=["plain", "binary"])
def test_a_file_git_takes_for_binary_or_splits_still_binds_its_documents(target, name, text, attributes):
    (target.repo / "scripts").mkdir()
    (target.repo / name).write_bytes(text)
    target.commit({} if attributes is None else {".gitattributes": attributes})
    target.commit({"README.md": "# app\n\nMore.\n"})
    plan = json.loads(target.prepare("--range", "HEAD~1..HEAD").stdout)
    assert (plan["files"], "verdict" in plan) == (["README.md"], False)


def test_two_paths_that_end_alike_after_a_line_break_hide_no_glob(target):
    (target.repo / "scripts").mkdir()
    (target.repo / "scripts/a\nb.sh").write_bytes(b"echo [x]\n")
    (target.repo / "scripts/c\nb.sh").write_bytes(b"# \x00\ncat *.md\n")
    target.commit({})
    target.commit({"README.md": "# app\n\nMore.\n"})
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")


@pytest.mark.parametrize(
    ("reader", "text", "doc"),
    [
        ("docs/build.sh", "cat chapter-*.md\n", "docs/chapter-1.md"),
        ("src/icons/build.py", "Path(__file__).parent.glob('icon-*.png')\n", "src/icons/icon-1.png"),
        ("src/icons/build.py", "Path(__file__).parent.rglob('icon-*.png')\n", "src/icons/small/icon-1.png"),
        ("docs/b\nc/build.sh", "cat chapter-*.md\n", "docs/b\nc/chapter-1.md"),
        ("Docs/build.sh", "cat [!A-Z]hapter-*.md\n", "Docs/chapter-1.md"),
        ("docs/[slug]/build.sh", "cat chapter-*.md\n", "docs/[slug]/chapter-1.md"),
    ],
    ids=["shell", "python", "folders-below", "folder-with-a-line-break", "class-that-tells-the-case", "folder-with-brackets"],
)
def test_a_glob_reaches_a_document_from_the_folder_of_its_own_file(target, reader, text, doc):
    target.commit({reader: text, doc: "one\n"})
    target.commit({doc.replace("-1", "x-1"): "new\n"})
    assert json.loads(target.prepare("--range", "HEAD~1..HEAD").stdout)["verdict"] == "skipped: docs-only"
    target.commit({doc: "two\n"})
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")


def test_many_lines_with_a_bracket_are_searched_in_linear_time(target, docs):
    target.commit({"data.json": '{"id": 1, "name": "item"}\n' * MANY})
    before = os.times().children_user
    assert len(list(docs.rows(target.repo, "HEAD", []))) == MANY
    assert os.times().children_user - before < SECONDS


def test_a_glob_only_the_start_of_the_range_holds_still_binds_its_document(target):
    target.commit({"docs/index.md": "Read ../*.md first.\n", "AGENTS.md": "Read docs/index.md.\n"})
    target.commit({"docs/index.md": "Nothing.\n", "README.md": "# app\n\nMore.\n"})
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")


def test_a_translation_catalogue_binds_no_document(target):
    target.commit({"locale/de.po": 'msgid "Read *.md"\nmsgstr "Lies *.md"\n'})
    target.commit({"README.md": "# app\n\nMore.\n"})
    assert json.loads(target.prepare("--range", "HEAD~1..HEAD").stdout)["verdict"] == "skipped: docs-only"


@pytest.mark.parametrize("kind", ["LITERAL", "GLOB", "NOGLOB"])
def test_the_pathspecs_the_caller_reads_never_change_what_binds_a_document(target, kind):
    target.commit({"locale/de.po": 'msgid "Read *.md"\nmsgstr "Lies *.md"\n'})
    target.commit({"README.md": "# app\n\nMore.\n"})
    target.commit({"scripts/collect.sh": "cat ../*.md\n"})
    target.commit({"README.md": "# app\n"})
    target.env[f"GIT_{kind}_PATHSPECS"] = "1"
    assert_plans_the_audit(target, "--range", "HEAD~1..HEAD")
    target.git("checkout", "-q", "--detach", "HEAD~2")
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
