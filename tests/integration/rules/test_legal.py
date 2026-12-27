import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from quality import db
from quality.legal import answers, index, recall
from tests.integration.support import edit_yaml, keep_rules, report, rules_copy
from tests.unit.needs import STEADY_YEAR, lacking
from tests.unit.stubs import install_stub

MIT = "MIT License\n\nPermission is hereby granted, free of charge, to any person obtaining a copy\nof this software\n"
GPL = "                    GNU GENERAL PUBLIC LICENSE\n                       Version 3, 29 June 2007\n"
SEED = {"LICENSE": MIT, "seed.py": "x = 1\n"}
CONFIG = ".quality/legal.yml"
FONT = '<link href="https://fonts.googleapis.com/css2?family=Inter" rel="stylesheet">\n'
LOCAL_FONT = '<link href="/static/fonts/inter.css" rel="stylesheet">\n'
TEMPLATE = "templates/base.html.j2"
PACKAGES = {"PyPI": {"apache-lib": {"*": "Apache-2.0"}, "gpl-lib": {"1.0": "GPL-3.0-only"}, "mit0-lib": {"*": "MIT-0"}}}
CLEAN = (100, 0, 0, [])
DEPENDENCY = "legal.dependency-license"
NO_DATA_NOTE = "unchecked: requirements.txt:1: legal.dependency-license has no licence data for this dependency in the bundle"


def bundle(tmp_path: Path) -> str:
    root = tmp_path / "bundle"
    (root / db.TRIVY_DIR).mkdir(parents=True)
    licenses = index.write_index(root, PACKAGES)
    db.write_manifest(root, datetime.now(timezone.utc), db.tree_digest(root), licenses)
    return str(root)


def legal(document: dict) -> tuple:
    hits = [(item["rule"], item["path"], item["line"]) for item in document["findings"] if item["rule"].startswith("legal.")]
    return document["legal"], document["legal_blockers"], document["legal_unchecked"], hits


def judged(target, mode: str, before: dict, after: dict, *flags: str) -> dict:
    """
    Args:
        target: Fixture repository.
        mode: staged or base.
        before: Files of the base side, path to text.
        after: Files the change writes on top of it.
        flags: Further check options.

    Returns:
        The JSON report of the change.
    """
    for path, text in before.items():
        target.write(path, text)
    target.start_feature(mode)
    for path, text in after.items():
        target.write(path, text)
    target.advance(mode)
    return report(target.judge(mode, "--json", *flags))


@pytest.mark.parametrize(
    "case",
    [
        (MIT, "apache-lib==2.0\n", CLEAN),
        (MIT, "mit0-lib==2.1\n", CLEAN),
        (MIT, "gpl-lib==1.0\n", (50, 1, 0, [(DEPENDENCY, "requirements.txt", 1)])),
        (GPL, "gpl-lib==1.0\n", CLEAN),
    ],
    ids=["apache-in-mit", "mit0-in-mit", "gpl-in-mit", "gpl-in-gpl"],
)
def test_dependency_license_follows_the_project_licence(target, mode, tmp_path, case):
    project, requirement, expected = case
    document = judged(target, mode, {**SEED, "LICENSE": project}, {"requirements.txt": requirement}, "--db", bundle(tmp_path))
    assert legal(document) == expected


def test_dependency_without_licence_data_is_unchecked_and_never_clean(target, mode, tmp_path):
    document = judged(target, mode, SEED, {"requirements.txt": "unknown-lib==3.0\n"}, "--db", bundle(tmp_path))
    assert legal(document) == (100, 0, 1, [])
    assert NO_DATA_NOTE in document["notes"]
    without_bundle = report(target.judge(mode, "--json", "--db", str(tmp_path / "none")))
    assert legal(without_bundle) == (100, 0, 1, [])


def test_oversized_lockfile_stays_an_unchecked_path_of_the_fast_tier(target, mode, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    edit_yaml(rules / "limits.yml", lambda document: document.update(blob_max_bytes=128))
    document = judged(target, mode, SEED, {"package-lock.json": lockfile("gpl-run")}, "--rules", str(rules))
    assert legal(document) == CLEAN
    assert document["unchecked"] == ["package-lock.json"]


def test_dependency_of_a_project_without_licence_file_is_unchecked(target, mode, tmp_path):
    document = judged(target, mode, {"seed.py": "x = 1\n"}, {"requirements.txt": "apache-lib==2.0\n"}, "--db", bundle(tmp_path))
    assert legal(document) == (100, 0, 1, [])
    assert any(note.startswith("unchecked: requirements.txt:1: ") for note in document["notes"])


def lockfile(*names: str) -> str:
    packages = {"": {"name": "app"}, "node_modules/gpl-dev": {"version": "1.0.0", "license": "GPL-3.0-only", "dev": True}}
    packages.update({f"node_modules/{name}": {"version": "1.0.0", "license": "GPL-3.0-only"} for name in names})
    return json.dumps({"lockfileVersion": 3, "packages": packages}, indent=2) + "\n"


@pytest.mark.parametrize(
    ("names", "expected"),
    [((), CLEAN), (("gpl-run",), (50, 1, 0, [(DEPENDENCY, "package-lock.json", 12)]))],
    ids=["dev-only", "runtime"],
)
def test_lockfile_licence_counts_only_runtime_dependencies(target, mode, names, expected):
    assert legal(judged(target, mode, SEED, {"package-lock.json": lockfile(*names)})) == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [(LOCAL_FONT, CLEAN), (FONT, (75, 0, 0, [("legal.external-request", TEMPLATE, 3)]))],
    ids=["self-hosted", "web-font"],
)
def test_external_request_in_a_template(target, mode, line, expected):
    document = judged(target, mode, {**SEED, TEMPLATE: "<html>\n" + LOCAL_FONT}, {TEMPLATE: "<html>\n" + LOCAL_FONT + line})
    assert legal(document) == expected


UNLICENSED = (50, 1, 0, [("legal.vendored-license", "vendor/lib", None)])
OWN_WAIVER = {"vendor/lib/.nocheck": "# nocheck: legal.vendored-license -- ours\n"}


@pytest.mark.parametrize(
    ("extra", "expected"),
    [({"vendor/lib/LICENSE": MIT}, CLEAN), ({}, UNLICENSED), (OWN_WAIVER, UNLICENSED)],
    ids=["with-licence", "without-licence", "waived-by-itself"],
)
def test_vendored_folder_needs_a_licence_file(target, mode, extra, expected):
    before = {**SEED, CONFIG: "vendored: [vendor/lib]\n"}
    assert legal(judged(target, mode, before, {"vendor/lib/lib.js": "export const a = 1;\n", **extra})) == expected


DECLARED = "legal.license-declared"
PYPROJECT = '[project]\nname = "app"\nlicense = "MIT"\n'


def declared(path: str, line: int | None) -> tuple:
    return 75, 0, 0, [(DECLARED, path, line)]


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (SEED, {"package.json": '{\n  "name": "app",\n  "license": "MIT"\n}\n'}, CLEAN),
        (SEED, {"package.json": '{\n  "name": "app",\n  "license": "GPL-3.0-only"\n}\n'}, declared("package.json", 3)),
        (SEED, {"a.py": "# SPDX-License-Identifier: MIT\ny = 1\n"}, CLEAN),
        (SEED, {"a.py": "# SPDX-License-Identifier: GPL-3.0-or-later\ny = 1\n"}, declared("a.py", 1)),
        (SEED, {"pyproject.toml": PYPROJECT}, CLEAN),
        ({"seed.py": "x = 1\n"}, {"pyproject.toml": PYPROJECT}, declared("pyproject.toml", None)),
    ],
    ids=["field-agrees", "field-differs", "header-agrees", "header-differs", "licence-file", "no-licence-file"],
)
def test_license_declared_agrees_with_the_licence_file(target, mode, before, after, expected):
    assert legal(judged(target, mode, before, after)) == expected


HEADER = "# SPDX-License-Identifier: "
OWN_HEADER = HEADER + "MIT\n"
FOREIGN_HEADER = HEADER + "GPL-3.0-only\n"
BEYOND_THE_TOP = "x = 1\n" * 1000
UNKNOWN = "Example Community License\n\nAll rights reserved.\n"
APACHE = "Apache License\nVersion 2.0, January 2004\n"
UNDECIDED = (100, 0, 1, [])


@pytest.mark.parametrize(
    ("licence", "text", "expected"),
    [
        (MIT, OWN_HEADER + "x = 1\n" + FOREIGN_HEADER, declared("a.py", 3)),
        (MIT, BEYOND_THE_TOP + FOREIGN_HEADER, declared("a.py", 1001)),
        (MIT, HEADER + "MIT AND GPL-3.0-only\n", declared("a.py", 1)),
        (UNKNOWN, FOREIGN_HEADER, UNDECIDED),
        (MIT, HEADER + "Apache-2.0\n", declared("a.py", 1)),
        (MIT, HEADER + "MIT AND (Apache-2.0 OR GPL-3.0-only)\n", CLEAN),
        (MIT, HEADER + "GPL-3.0-only OR MIT\n", CLEAN),
        (MIT, HEADER + "MIT AND\n", UNDECIDED),
        (APACHE, HEADER + "Apache-2.0 AND MIT\n", UNDECIDED),
        (APACHE, HEADER + "Apache-2.0\n", CLEAN),
        (MIT, OWN_HEADER + f'TEXT = "{FOREIGN_HEADER[:-1]}"\n', CLEAN),
        (MIT, OWN_HEADER + "x = 1\n" + HEADER + "Apache-2.0\n", CLEAN),
        (APACHE, HEADER + "Apache-2.0\n" + FOREIGN_HEADER, UNDECIDED),
        (MIT, HEADER + "MIT, GPL-3.0-only\n", UNDECIDED),
    ],
    ids=[
        "below-the-own-one",
        "beyond-the-top",
        "needs-both",
        "unknown-project-licence",
        "allowed-but-not-the-own-one",
        "needs-an-allowed-one",
        "offers-the-own-one",
        "does-not-parse",
        "project-licence-without-allowlist",
        "own-licence-without-allowlist",
        "string",
        "allowed-below-the-own-one",
        "below-a-licence-without-allowlist",
        "cut-off",
    ],
)
def test_every_spdx_header_agrees_with_the_project_licence(target, mode, licence, text, expected):
    assert legal(judged(target, mode, {**SEED, "LICENSE": licence}, {"a.py": text})) == expected


def test_a_manifest_field_that_needs_a_foreign_licence_is_a_finding(target, mode):
    manifest = PYPROJECT.replace('"MIT"', '"MIT AND GPL-3.0-only"')
    assert legal(judged(target, mode, SEED, {"pyproject.toml": manifest})) == declared("pyproject.toml", 3)


def test_a_header_of_an_unknown_project_licence_is_named_in_a_note(target, mode):
    files = dict.fromkeys(["a.py", "b.py", "c.py"], FOREIGN_HEADER) | {"d.py": OWN_HEADER}
    document = judged(target, mode, {**SEED, "LICENSE": UNKNOWN}, files)
    notes = [note for note in document["notes"] if "legal.license-declared" in note]
    assert [note.split(": ")[1] for note in notes] == ["a.py:1", "d.py:1"]
    assert notes[0].endswith("; the same licence stands in 2 more places")
    assert legal(document)[2] == 4


def test_a_missing_licence_file_fails_code_scanning(target, tmp_path):
    rules = rules_copy(tmp_path / "rules")
    keep_rules(rules, lambda rule: rule["id"] == DECLARED or isinstance(rule.get("enforcer"), str))
    target.write("pyproject.toml", PYPROJECT)
    target.commit()
    sarif = tmp_path / "out.sarif"
    result = target.check("--all", "--sarif", str(sarif), "--rules", str(rules))
    assert result.returncode == 1, result.stderr
    runs = json.loads(sarif.read_text(encoding="utf-8"))["runs"]
    assert [item["level"] for run in runs for item in run["results"] if item["ruleId"] == DECLARED] == ["error"]


REUSE_READY = "# SPDX-FileCopyrightText: 2026 Example\n# SPDX-License-Identifier: MIT\ny = 1\n"


@pytest.mark.parametrize(
    ("config", "text", "expected"),
    [
        ("reuse: false\n", "y = 1\n", CLEAN),
        ("reuse: true\n", REUSE_READY, CLEAN),
        ("reuse: true\n", "y = 1\n", (75, 0, 0, [("legal.reuse", "a.py", None)])),
    ],
    ids=["not-opted-in", "reuse-data", "missing-reuse-data"],
)
def test_reuse_only_in_a_repository_that_opts_in(target, mode, config, text, expected):
    before = {**SEED, "LICENSES/MIT.txt": MIT, CONFIG: config}
    assert legal(judged(target, mode, before, {"a.py": text})) == expected


def test_hits_on_unchanged_lines_never_count(target, mode, tmp_path):
    before = {
        **SEED,
        CONFIG: "vendored: [vendor/lib]\n",
        "requirements.txt": "gpl-lib==1.0\n",
        TEMPLATE: "<html>\n" + FONT,
        "a.py": "# SPDX-License-Identifier: GPL-3.0-or-later\ny = 1\n",
        "vendor/lib/lib.js": "export const a = 1;\n",
    }
    after = {
        "requirements.txt": "gpl-lib==1.0\napache-lib==2.0\n",
        TEMPLATE: "<html>\n" + FONT + "<p>hello</p>\n",
        "a.py": "# SPDX-License-Identifier: GPL-3.0-or-later\ny = 2\n",
        "vendor/lib/lib.js": "export const a = 2;\n",
    }
    assert legal(judged(target, mode, before, after, "--db", bundle(tmp_path))) == CLEAN
    whole = report(target.check("--all", "--json", "--db", bundle(tmp_path / "whole")))
    assert legal(whole)[:3] == (None, None, None)
    assert {hit[0] for hit in legal(whole)[3]} == {DEPENDENCY, "legal.external-request", DECLARED, "legal.vendored-license"}


ORIGIN = "legal.foreign-origin"
COPYRIGHT = "legal.foreign-copyright"
GPL_HEADER = (
    "# Copyright (C) 2024 Foreign Author <foreign@example.org>\n"
    "#\n"
    "# This program is free software: you can redistribute it and/or modify\n"
    "# it under the terms of the GNU General Public License as published by\n"
    "# the Free Software Foundation, either version 3 of the License, or\n"
    "# (at your option) any later version.\n"
)
OWNED_MIT = MIT.replace("\n\n", "\n\nCopyright (c) 2026 Example Project\n\n", 1)
MIT_HEADER = "# Copyright (c) 2026 {holder}\n# SPDX-License-Identifier: MIT\n"


def origin_rules(tmp_path) -> Path:
    rules = rules_copy(tmp_path / "rules", True)
    keep_rules(rules, lambda rule: rule.get("tier") != "deep" or rule["id"].startswith("legal."))
    return rules


def origin_report(target, tmp_path, files: tuple, rules: Path) -> dict:
    """
    Args:
        target: Fixture repository.
        tmp_path: Scratch directory of the test.
        files: Files of the base side and files the change writes on top of
            it, each path to text.
        rules: Rule data of origin_rules().

    Returns:
        The JSON report of the change under --base, which runs the deep tier.
    """
    before, after = files
    return judged(target, "base", before, after, "--rules", str(rules), "--db", bundle(tmp_path))


def origin_judged(target, tmp_path, before: dict, after: dict) -> tuple:
    return legal(origin_report(target, tmp_path, (before, after), origin_rules(tmp_path)))


@pytest.mark.parametrize(
    ("before", "after", "expected"),
    [
        (SEED, {"a.py": GPL_HEADER + "y = 1\n"}, (50, 1, 0, [(ORIGIN, "a.py", 3)])),
        (SEED, {"a.py": "y = 1\n"}, CLEAN),
        ({**SEED, "a.py": GPL_HEADER + "y = 1\n"}, {"a.py": GPL_HEADER + "y = 2\n"}, CLEAN),
        (
            {**SEED, "LICENSE": OWNED_MIT},
            {"a.py": MIT_HEADER.format(holder="Example Project") + "y = 1\n"},
            CLEAN,
        ),
        (
            {**SEED, "LICENSE": OWNED_MIT},
            {"a.py": MIT_HEADER.format(holder="Foreign Author") + "y = 1\n"},
            (75, 0, 0, [("legal.foreign-copyright", "a.py", 1)]),
        ),
        (SEED, {"a.py": 'REFUSED = "GPL-3.0"\ny = 1\n'}, CLEAN),
        (SEED, {"a.py": "# SPDX-License-Identifier: GPL-3.0-or-later\ny = 1\n"}, declared("a.py", 1)),
    ],
    ids=[
        "gpl-header-in-mit",
        "no-header",
        "gpl-header-at-base",
        "own-mit-header",
        "foreign-mit-header",
        "licence-reference",
        "spdx-identifier",
    ],
)
def test_foreign_origin_judges_licence_texts_by_the_project_licence(target, tmp_path, before, after, expected):
    assert origin_judged(target, tmp_path, before, after) == expected


def test_foreign_origin_scans_a_file_scancode_skips_by_its_name(target, tmp_path):
    after = {".gitattributes": GPL_HEADER + "* text=auto\n"}
    assert origin_judged(target, tmp_path, SEED, after) == (50, 1, 0, [(ORIGIN, ".gitattributes", 3)])


def test_foreign_origin_judges_each_chunk_of_a_split_command(target, tmp_path):
    rules = origin_rules(tmp_path)
    edit_yaml(rules / "limits.yml", lambda document: document.update(argv_max_bytes=1))
    after = {"a.py": "y = 1\n", "b.py": GPL_HEADER + "y = 1\n", "c.py": "z = 1\n"}
    document = origin_report(target, tmp_path, (SEED, after), rules)
    assert legal(document) == (50, 1, 0, [(ORIGIN, "b.py", 3)])


@pytest.fixture
def licence_scan(target, tmp_path):
    rules = str(origin_rules(tmp_path))

    def scan(home: Path, *args: str, path_value: str | None) -> dict:
        """
        Args:
            home: The cache folder of the user.
            args: Further options.
            path_value: PATH, or None for the caller's.

        Returns:
            The JSON report of both scancode rules over the whole index.
        """
        flags = ("--all", "--json", "--rules", rules, "--rule", ORIGIN, "--rule", COPYRIGHT)
        return report(target.check(*flags, *args, path_value=path_value, extra_env={"XDG_CACHE_HOME": str(home)}))

    return scan


@pytest.fixture
def steady_year():
    """
    Returns:
        A function that hands back what a test is about to judge of the store,
        once the date still lets the store keep and use answers. The test is
        skipped when it does not, at its start or at such a later look.
    """

    def judged(seen):
        if recall.year() is None:
            lacking(STEADY_YEAR, "it turns within a day")
        return seen

    return judged(judged)


def kept(home: Path) -> list:
    return sorted(path.name for path in home.glob("quality/scancode/*"))


def test_the_licence_scan_finds_the_same_with_and_without_its_store(target, tmp_path, licence_scan, steady_year):
    target.write("LICENSE", OWNED_MIT)
    target.write("a.py", GPL_HEADER + "y = 1\n")
    target.write("b.py", MIT_HEADER.format(holder="Foreign Author") + "y = 1\n")
    target.write("own.py", MIT_HEADER.format(holder="Example Project") + "y = 1\n")
    target.commit()
    bare = licence_scan(tmp_path / "bare", "--no-scan-store", path_value=None)
    assert {(hit["rule"], hit["path"]) for hit in bare["findings"]} == {(ORIGIN, "a.py"), (COPYRIGHT, "b.py")}
    assert kept(tmp_path / "bare") == []
    first = licence_scan(tmp_path / "cache", path_value=None)
    entries = kept(tmp_path / "cache")
    assert len(steady_year(entries)) == 4
    assert steady_year([first, licence_scan(tmp_path / "cache", path_value=None)]) == [bare, bare]
    target.write("own.py", GPL_HEADER + "y = 2\n")
    target.stage()
    changed = licence_scan(tmp_path / "cache", path_value=None)
    assert changed == licence_scan(tmp_path / "bare", "--no-scan-store", path_value=None) != bare
    assert len(steady_year(set(kept(tmp_path / "cache")) - set(entries))) == 1


def stubbed(target, root: Path) -> None:
    """
    Args:
        target: Fixture repository, which gets a file with a foreign licence
            under its own MIT licence.
        root: Folder the stub of scancode goes into, installed like the real
            one and logging to <root>/log.
    """
    target.write("LICENSE", MIT)
    target.write("a.py", "GPL\n")
    target.commit()
    install_stub(root / "bin", "scancode", "python/scancode.py", {"log": root / "log", "errors": "", "exit": 0})
    rules = root / "lib" / "python3.14" / "site-packages" / recall.RULE_INDEX
    rules.parent.mkdir(parents=True)
    rules.write_bytes(b"rules")


@pytest.fixture
def stub_scan(target, tmp_path, licence_scan):
    stubbed(target, tmp_path / "scanner")
    path_value = os.pathsep.join([str(tmp_path / "scanner" / "bin"), os.environ["PATH"]])

    def scan(home: Path, *args: str) -> tuple:
        """
        Args:
            home: The cache folder of the user.
            args: Further options.

        Returns:
            The rules of the findings and how often the scanner has run so far.
        """
        found = [hit["rule"] for hit in licence_scan(home, *args, path_value=path_value)["findings"]]
        return found, len((tmp_path / "scanner" / "log").read_text(encoding="utf-8").splitlines())

    return scan


def test_a_repository_cannot_bring_a_store_of_its_own(target, tmp_path, stub_scan, steady_year):
    assert steady_year(stub_scan(tmp_path / "cache")) == ([ORIGIN], 1)
    for entry in (tmp_path / "cache" / "quality" / "scancode").iterdir():
        body = entry.read_text(encoding="utf-8").partition("\n")[2].replace("GPL-3.0-or-later", "MIT")
        entry.write_text(f"{answers.sealed(entry.name, body)}\n{body}", encoding="utf-8")
    assert steady_year(stub_scan(tmp_path / "cache")) == ([], 1)
    for name in ("brought", ".cache", ".quality"):
        shutil.copytree(tmp_path / "cache", target.path / name)
    target.write(".quality/scancode.yml", "scan_store: brought\n")
    target.commit()
    assert steady_year(stub_scan(target.path / "brought")) == ([ORIGIN], 2)
    assert steady_year(stub_scan(tmp_path / "fresh")) == ([ORIGIN], 3)


def test_the_switch_goes_without_the_store(tmp_path, stub_scan, steady_year):
    assert steady_year(stub_scan(tmp_path / "cache", "--no-scan-store")) == ([ORIGIN], 1)
    assert kept(tmp_path / "cache") == []
    assert steady_year(stub_scan(tmp_path / "cache")) == ([ORIGIN], 2)
    assert steady_year(stub_scan(tmp_path / "cache", "--no-scan-store")) == ([ORIGIN], 3)


def test_a_cache_folder_that_cannot_be_made_leaves_the_check_as_it_was(tmp_path, stub_scan):
    (tmp_path / "cache").write_text("a file, so nothing can be made below it", encoding="utf-8")
    assert stub_scan(tmp_path / "cache") == ([ORIGIN], 1)
    assert stub_scan(tmp_path / "cache") == ([ORIGIN], 2)
