import pytest

from quality.generic.documents.update import holds
from tests.unit.documents.support import side_of

SETTINGS = {"project": "infinito-nexus/quality", "since": "2.0.0"}
SHA = "0" * 40
REUSED = "jobs:\n  quality:\n    uses: infinito-nexus/quality/.github/workflows/check.yml@{}\n"
IMAGE = "jobs:\n  quality:\n    container: ghcr.io/infinito-nexus/quality:{}\n"
FLAKE = 'env:\n  QUALITY_TAG: {}\njobs:\n  quality:\n    steps:\n      - run: nix run "github:infinito-nexus/quality/${{QUALITY_TAG}}#quality" -- check --all\n'


def judged(root, *workflows: str) -> bool:
    files = {f".github/workflows/{number}.yml": text for number, text in enumerate(workflows)}
    return holds(side_of(root, {"README.md": "# Engine\n", **files}), SETTINGS, "test")


@pytest.mark.parametrize(
    ("version", "since"),
    [
        ("v2.0.0", True),
        ("v2.0.1", True),
        ("v10.0.0", True),
        (f"{SHA} # v2.0.0", True),
        (f"{SHA} # 2.1.0", True),
        ("v2", True),
        ("v1.10.2", False),
        ("v1.99.99", False),
        (f"{SHA} # v1.8.1", False),
        (SHA, False),
        ("main", False),
        ("feature/v2.0.0-form", False),
    ],
)
def test_a_repository_is_judged_from_the_release_its_workflow_calls(tmp_path, version, since):
    assert judged(tmp_path, REUSED.format(version)) is since


@pytest.mark.parametrize(("version", "since"), [("2.0.0", True), ("v2.0.0", True), ("1.9.0", False), ("latest", False)])
def test_an_image_and_a_flake_are_calls_too(tmp_path, version, since):
    assert judged(tmp_path / "image", IMAGE.format(version)) is since
    assert judged(tmp_path / "flake", FLAKE.format(version)) is since


@pytest.mark.parametrize(
    "call",
    [
        "run: nix profile install github:infinito-nexus/quality/{}",
        "run: nix run github:infinito-nexus/quality/{} -- check --all",
        "run: nix run github:infinito-nexus/quality?ref={}",
        "uses: Infinito-Nexus/Quality/.github/workflows/quality.yml@{}",
        "run: pip install git+https://github.com/infinito-nexus/quality.git@{}",
        "run: curl -L https://github.com/infinito-nexus/quality/archive/refs/tags/{}.tar.gz",
        "run: curl -L https://github.com/infinito-nexus/quality/releases/download/{}/quality.whl",
        "run: nix run 'git+https://github.com/infinito-nexus/quality?shallow=1&ref=refs/tags/{}'",
        "run: docker run ghcr.io/infinito-nexus/quality:\"{}\" check",
        "run: git clone --branch {} https://github.com/infinito-nexus/quality/",
        "run: gh repo clone infinito-nexus/quality -- --branch={}",
        "run: gh release download {} --repo infinito-nexus/quality",
        "uses: infinito-nexus/quality/.github/workflows/check.yml@{} # https://github.com/infinito-nexus/quality and python 3.12",
    ],
    ids=["profile", "run", "query", "other-case", "package", "archive", "download", "later-query", "quoted-tag", "clone", "clone-with-gh", "download-with-gh", "note"],
)
def test_every_way_to_name_a_release_is_a_call(tmp_path, call):
    job = "jobs:\n  quality:\n    steps:\n      - {}\n"
    assert judged(tmp_path / "new", job.format(call.format("v2.0.0")))
    assert not judged(tmp_path / "old", job.format(call.format("v1.10.2")))


@pytest.mark.parametrize(
    "call",
    [
        "run: git clone https://github.com/infinito-nexus/quality",
        "uses: actions/checkout@v6\n        with:\n          repository: infinito-nexus/quality\n          ref: v1.10.2",
        "run: nix run github:infinito-nexus/quality",
        "uses: infinito-nexus/quality/.github/workflows/check.yml@main # needs python 3.12",
        "run: nix run github:infinito-nexus/quality/$REF\n        env:\n          REF: main # needs python 3.12",
    ],
    ids=["clone", "checkout", "newest", "branch-with-a-note", "variable-with-a-note"],
)
def test_a_call_whose_release_stays_unknown_keeps_the_rules_silent(tmp_path, call):
    assert not judged(tmp_path, f"jobs:\n  quality:\n    steps:\n      - {call}\n")


@pytest.mark.parametrize(
    "text",
    [
        'run: git fetch https://github.com/infinito-nexus/quality "$SHA"',
        "run: echo 'See https://github.com/infinito-nexus/quality/blob/main/docs/rules/readme-form.md'",
        "run: gh api repos/infinito-nexus/quality/releases/latest",
        "run: gh issue list --repo infinito-nexus/quality",
        "name: The rules of https://github.com/infinito-nexus/quality",
        "run: 'true' # nix run github:infinito-nexus/quality/v1.10.2",
    ],
    ids=["fetch", "link", "api", "issues", "name", "comment"],
)
def test_a_text_that_only_names_the_project_calls_nothing(tmp_path, text):
    job = f"jobs:\n  quality:\n    steps:\n      - {text}\n"
    assert judged(tmp_path / "alone", job)
    assert judged(tmp_path / "beside-a-call", job, REUSED.format("v2.0.0"))


def test_a_repository_without_such_a_workflow_is_judged(tmp_path):
    named = "# uses: infinito-nexus/quality/.github/workflows/check.yml@v1.8.1\njobs:\n  a:\n    if: github.repository == 'infinito-nexus/quality'\n    uses: infinito-nexus/quality-tools/.github/workflows/check.yml@v1.0.0\n"
    assert judged(tmp_path / "none")
    assert judged(tmp_path / "named", named)


def test_the_oldest_call_decides(tmp_path):
    assert not judged(tmp_path / "older", REUSED.format("v2.0.0"), IMAGE.format("1.9.0"))
    assert judged(tmp_path / "newer", REUSED.format("v2.0.0"), IMAGE.format("2.1.0"))


def test_only_the_workflows_of_the_repository_count(tmp_path):
    side = side_of(tmp_path, {"docs/.github/workflows/ci.yml": REUSED.format("v1.0.0"), ".github/workflows/old/ci.yml": REUSED.format("v1.0.0")})
    assert holds(side, SETTINGS, "test")
