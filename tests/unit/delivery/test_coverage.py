import pytest

from quality.declared.dependabot import MOST_CHARACTERS, Folders, updates
from tests.unit.delivery.support import rows
from tests.unit.timing import SLOWDOWN_LIMIT, slowdowns

COVERAGE = "repo.bots.dependabot-coverage"
CONFIG = ".github/dependabot.yml"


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
        ("!a", "!a", True, True),
    ],
)
def test_a_directory_names_and_covers_folders(pattern, folder, held, covered):
    named = Folders([(1, "/other"), (2, pattern)])
    assert (named.holds(folder), named.covers(folder)) == (held, covered)


@pytest.mark.parametrize(
    ("folders", "expected"),
    [(set(), [1, 1, 2, 3]), ({""}, [1, 3]), ({"a"}, [1, 1]), ({"b/c"}, [1, 1, 3]), ({"", "a"}, [1])],
    ids=["none", "root", "folder", "deeper", "both"],
)
def test_the_directories_that_name_no_folder(folders, expected):
    assert Folders([(1, "/"), (1, "/gone"), (2, "**"), (3, "/a")]).unheld(folders) == expected


@pytest.mark.parametrize(
    "build",
    [lambda size: ("**/" * size + "x", "a/" * size + "b"), lambda size: ("*a" * size, "a" * size + "b")],
    ids=["folders", "stars"],
)
def test_a_hostile_directory_takes_linear_time(build):
    def asked(pair: tuple) -> None:
        assert not Folders([(1, pair[0])]).holds(pair[1])

    assert min(slowdowns(asked, 60, build)) < SLOWDOWN_LIMIT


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
        (config("npm", "/app") + "    exclude-paths: [web/**, '!web/package.json']\n", "web/package.json", False),
        (config("npm", "/app") + "    exclude-paths: ['!app/**']\n", "web/package.json", True),
        ("updates:\n  - {package-ecosystem: npm, directory: /web}\n", "web/package.json", False),
        ("updates:\n  - {package-ecosystem: npm, directory: /app}\n  - {package-ecosystem: npm, directory: /web}\n", "web/package.json", False),
        ("updates: [\n", "web/package.json", True),
        ("updates: " + "[" * 5000, "web/package.json", True),
        ("updates:\n  - text\n  - {package-ecosystem: [npm], directory: {a: b}}\n", "web/package.json", True),
        (config("pip", "/web"), "web/requirements.txt", False),
        (config("pip", "/"), "web/requirements.in", False),
        (config("pip", "/"), "web/pyproject.toml", True),
        (config("pip", "/"), "web/api/requirements.txt", True),
        (config("uv", "/"), "web/pyproject.toml", False),
        (config("uv", "/"), "requirements.txt", False),
        (config("uv", "/"), "web/requirements.txt", True),
        (config("docker", "/"), "Dockerfile.dockerignore", False),
    ],
)
def test_a_manifest_is_covered_by_an_update(tmp_path, text, manifest, gap):
    files = {CONFIG: text, manifest: "a\n"}
    assert rows(tmp_path, COVERAGE, files, [manifest]) == ([(manifest, None)] if gap else [])


def test_a_directory_of_an_update_reads_a_manifest(tmp_path):
    files = {CONFIG: config("pip", "/", "/gone", "/web/*"), "requirements.txt": "a\n", "web/api/setup.py": "a\n"}
    assert rows(tmp_path, COVERAGE, files, list(files)) == [(CONFIG, 5)]
    assert rows(tmp_path / "none", COVERAGE, {"package.json": "{}\n"}, ["package.json"]) == []


def test_an_excluded_manifest_gives_no_other_directory_something_to_read(tmp_path):
    files = {CONFIG: config("pip", "/", "/gone") + "    exclude-paths: [old/**]\n", "requirements.txt": "a\n", "old/setup.py": "a\n"}
    assert rows(tmp_path, COVERAGE, files, list(files)) == [(CONFIG, 5)]


def test_a_config_past_the_bound_is_one_finding_and_no_silence(tmp_path):
    files = {CONFIG: config("npm", "/" + "a" * MOST_CHARACTERS), "web/package.json": "{}\n"}
    assert rows(tmp_path, COVERAGE, files, list(files)) == [(CONFIG, None)]
    assert rows(tmp_path / "manifest", COVERAGE, files, ["web/package.json"]) == []


def aliased(size: int) -> bytes:
    folders = ", ".join(["/a"] * size)
    return f"x: &d [{folders}]\nupdates:\n".encode() + b"  - {package-ecosystem: npm, directories: *d}\n" * size


def test_a_list_of_directories_shared_by_every_entry_takes_linear_time():
    assert updates(aliased(1000)) is None
    assert min(slowdowns(updates, 100, aliased)) < SLOWDOWN_LIMIT
