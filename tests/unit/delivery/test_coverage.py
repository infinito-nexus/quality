import time
from pathlib import Path

import pytest

from quality.adapters.builtin import run_builtin
from quality.declared.dependabot import Folders
from tests.unit.deep.support import bound_of, snapshot_of

FIXTURES = Path(__file__).parents[1] / "fixtures" / "delivery"
CONFIG = ".github/dependabot.yml"
CODEQL = ".github/workflows/codeql.yml"
SECONDS = 5


def rows(root, rule: str, files: dict, checked: list) -> list:
    item = bound_of(rule, "builtin", dict.fromkeys(checked, "yaml"))
    return sorted((hit.path, hit.line) for hit in run_builtin(item, snapshot_of(root, files), {}))


def config(ecosystem: str, *directories: str) -> str:
    return f"updates:\n  - package-ecosystem: {ecosystem}\n    directories:\n" + "".join(f"      - {name!r}\n" for name in directories)


@pytest.mark.parametrize(
    ("pattern", "folder", "held", "covered"),
    [
        ("/", "", True, True),
        ("/", "a", False, True),
        ("**", "a/b", True, True),
        ("**/*", "", True, True),
        ("**/*", "a/b", True, True),
        ("/a", "a", True, True),
        ("/a/", "a/b", False, True),
        ("/a", "ab", False, False),
        ("/a", "", False, False),
        ("a/*/c", "a/b/c", True, True),
        ("a/*/c", "a/b/b/c", False, False),
        ("a/**/c", "a/b/b/c", True, True),
        ("/a[b]", "ab", False, False),
        ("/a[b]", "a[b]", True, True),
        ("!a", "b", False, False),
    ],
)
def test_a_directory_names_and_covers_folders(pattern, folder, held, covered):
    assert (Folders(pattern).holds(folder), Folders(pattern).covers(folder)) == (held, covered)


def test_a_hostile_directory_takes_linear_time():
    started = time.monotonic()
    assert not Folders("**/" * 500 + "x").holds("a/" * 500 + "b")
    assert not Folders("*a" * 5000).holds("a" * 9999 + "b")
    assert time.monotonic() - started < SECONDS


@pytest.mark.parametrize(
    ("text", "manifest", "gap"),
    [
        (config("npm", "/"), "web/package.json", False),
        (config("npm", "/web"), "web/package.json", False),
        (config("npm", "/app"), "web/package.json", True),
        (config("cargo", "/"), "web/package.json", True),
        (config("bun", "/"), "web/package.json", False),
        (config("npm", "/app"), "web/package.json.j2", False),
        (config("npm", "/app"), ".cache/package.json", False),
        (config("npm", "/app"), ".pre-commit-config.yaml", True),
        (config("npm", "/app") + "    exclude-paths: [web/**]\n", "web/package.json", False),
        ("updates:\n  - {package-ecosystem: npm, directory: /web}\n", "web/package.json", False),
        ("updates: [\n", "web/package.json", True),
        ("updates:\n  - text\n  - {package-ecosystem: [npm], directory: {a: b}}\n", "web/package.json", True),
        (config("pip", "/web"), "web/requirements.txt", False),
        (config("pip", "/"), "web/requirements.in", False),
        (config("pip", "/"), "web/pyproject.toml", True),
        (config("pip", "/"), "web/api/requirements.txt", True),
        (config("uv", "/"), "web/pyproject.toml", False),
        (config("docker", "/"), "Dockerfile.dockerignore", False),
    ],
)
def test_a_manifest_is_covered_by_an_update(tmp_path, text, manifest, gap):
    files = {CONFIG: text, manifest: "a\n"}
    assert rows(tmp_path, "repo.bots.dependabot-coverage", files, [manifest]) == ([(manifest, None)] if gap else [])


def test_a_directory_of_an_update_reads_a_manifest(tmp_path):
    files = {CONFIG: config("pip", "/", "/gone", "/web/*"), "requirements.txt": "a\n", "web/api/setup.py": "a\n"}
    assert rows(tmp_path, "repo.bots.dependabot-coverage", files, list(files)) == [(CONFIG, 5)]
    assert rows(tmp_path / "none", "repo.bots.dependabot-coverage", {"package.json": "{}\n"}, ["package.json"]) == []


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"a.py": "\n"}, [10]),
        ({"a.py": "\n", "a.go": "\n"}, []),
        ({"a.py": "\n", "a.go": "\n", "a.ts": "\n"}, [15]),
        ({"a.go": "\n", ".cache/a.ts": "\n"}, [7]),
    ],
    ids=["surplus", "equal", "missing", "matrix-list"],
)
def test_codeql_scans_the_languages_of_the_repository(tmp_path, files, expected):
    text = (FIXTURES / "codeql.yml").read_text(encoding="utf-8")
    assert rows(tmp_path, "repo.bots.codeql-languages", {CODEQL: text, **files}, [CODEQL]) == [(CODEQL, line) for line in expected]


@pytest.mark.parametrize(
    ("languages", "expected"),
    [
        ("languages: actions, python", []),
        ("languages: 'actions,javascript'", [5, 7]),
        ("languages: ${{ inputs.languages }}", []),
        ("languages: ${{ matrix.language }}", []),
        ("queries: security-extended", []),
    ],
    ids=["equal", "both", "expression", "no-matrix", "own-choice"],
)
def test_codeql_languages_may_stand_in_the_step(tmp_path, languages, expected):
    text = f"on: push\njobs:\n  a:\n    steps:\n      - uses: github/codeql-action/init@v4\n        with:\n          {languages}\n"
    assert rows(tmp_path, "repo.bots.codeql-languages", {CODEQL: text, "a.py": "\n"}, [CODEQL]) == [(CODEQL, line) for line in expected]
