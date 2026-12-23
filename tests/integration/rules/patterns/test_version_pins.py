import pytest

from tests.integration.support import findings_of_rule

SERVICES = "roles/app/meta/services.yml"
PINS_FILE = ".quality/pins.yml"
PINS_TEXT = (
    "sources:\n"
    "  - files: [roles/*/meta/services.yml]\n"
    "    image: image\n"
    "    version: version\n"
    "waiver: 'nocheck:\\s*docker-version'\n"
)
DEPENDABOT = ".github/dependabot.yml"
WORKFLOW = ".github/workflows/ci.yml"
USES_WORKFLOW = "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    steps:\n      - uses: actions/checkout@v4\n"


def dependabot(*updates: tuple) -> str:
    """
    Args:
        updates: Pairs of package ecosystem and directory line.

    Returns:
        A dependabot.yml with one weekly update per pair.
    """
    body = "".join(
        f"  - package-ecosystem: {ecosystem}\n    {folders}\n    schedule:\n      interval: weekly\n"
        for ecosystem, folders in updates
    )
    return f"version: 2\nupdates:\n{body}"


def found(target, rule: str, files: dict) -> list:
    for path, text in files.items():
        target.write(path, text)
    target.stage()
    return findings_of_rule(target.check("--staged", "--json"), rule)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("FROM python\n", [("Dockerfile", 1)]),
        ("FROM python:latest\n", [("Dockerfile", 1)]),
        ("FROM python:slim\n", [("Dockerfile", 1)]),
        ("FROM python:3.12-slim\n", []),
        ("FROM python@sha256:0123abcd\n", []),
        ("FROM python:3.12@sha256:0123abcd\n", []),
    ],
    ids=["untagged", "latest", "no-number", "version", "digest-only", "tag-and-digest"],
)
def test_image_pin_class_judges_the_tag_of_a_from(target, text, expected):
    assert found(target, "version.image-pin-class", {"Dockerfile": text}) == expected


def test_image_pin_class_reads_compose_and_workflow_containers(target):
    files = {
        "compose.yml": "services:\n  a:\n    image: nginx\n  b:\n    image: nginx:1.27\n",
        WORKFLOW: "on: push\njobs:\n  a:\n    runs-on: ubuntu-24.04\n    container: node:latest\n    steps: []\n",
    }
    assert found(target, "version.image-pin-class", files) == [(WORKFLOW, 5), ("compose.yml", 3)]


def test_a_declared_source_puts_its_pins_under_the_version_rules(target):
    services = "app:\n  image: python\n  version: latest\n"
    assert found(target, "version.image-pin-class", {SERVICES: services, PINS_FILE: PINS_TEXT}) == [(SERVICES, 3)]


def test_an_image_without_the_version_key_of_its_source_pins_nothing(target):
    services = "app:\n  image: python\n  version: \"3.12\"\n  update:\n    image: python\nold:\n  image: python:latest\n"
    assert found(target, "version.image-pin-class", {SERVICES: services, PINS_FILE: PINS_TEXT}) == [(SERVICES, 7)]


def test_without_a_pins_file_only_built_in_discovery_runs(target):
    services = "app:\n  image: python\n  version: latest\n"
    assert found(target, "version.image-pin-class", {SERVICES: services}) == []


def test_a_waiver_marker_above_the_version_keeps_the_pin(target):
    services = "app:\n  image: python\n  # nocheck: docker-version  held for a dependency\n  version: latest\n"
    assert found(target, "version.image-pin-class", {SERVICES: services, PINS_FILE: PINS_TEXT}) == []


def test_a_marker_that_waives_nothing_is_misplaced(target):
    services = (
        "app:\n  image: python\n  # nocheck: docker-version  held\n  version: \"3.12\"\n"
        "db:\n  image: postgres\n  version: \"16\"\n  # nocheck: docker-version  after the pin\n"
        "# nocheck: docker-version  alone\n"
    )
    assert found(target, "version.waiver-placement", {SERVICES: services, PINS_FILE: PINS_TEXT}) == [(SERVICES, 8), (SERVICES, 9)]


def test_a_marker_without_a_pins_file_is_not_judged(target):
    services = "db:\n  image: postgres\n  version: \"16\"\n  # nocheck: docker-version  after the pin\n"
    assert found(target, "version.waiver-placement", {SERVICES: services}) == []


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        (dependabot(("docker", "directory: /")), [("svc/Dockerfile", 1)]),
        (dependabot(("docker", "directories: [/, /svc]")), []),
        (dependabot(("docker", "directories: [/, /svc/*]")), [("svc/Dockerfile", 1)]),
        (dependabot(("docker", "directories: [/, '/**']")), []),
        (dependabot(("npm", "directory: /")), [("Dockerfile", 1), ("svc/Dockerfile", 1)]),
        (None, []),
    ],
    ids=["root-only", "listed-folders", "glob-below-only", "recursive", "other-ecosystem", "no-dependabot-file"],
)
def test_unwatched_pin_follows_the_ecosystem_and_directory_of_dependabot(target, config, expected):
    files = {"Dockerfile": "FROM python:3.12\n", "svc/Dockerfile": "FROM python:3.12\n"}
    if config is not None:
        files[DEPENDABOT] = config
    assert found(target, "version.unwatched-pin", files) == expected


def test_a_recursive_directory_glob_covers_every_folder_below_the_root(target):
    files = {
        "svc/deep/compose.yml": "services:\n  a:\n    image: nginx:1.27\n",
        DEPENDABOT: dependabot(("docker-compose", "directories: ['**/*']")),
    }
    assert found(target, "version.unwatched-pin", files) == []


def test_an_image_with_the_local_tag_is_neither_unpinned_nor_unwatched(target):
    files = {"Dockerfile": "FROM built-here:local\n", DEPENDABOT: dependabot(("npm", "directory: /"))}
    assert found(target, "version.unwatched-pin", files) == []
    assert found(target, "version.image-pin-class", {}) == []


def test_unwatched_pin_covers_workflow_actions_and_leaves_declared_pins_open(target):
    files = {
        WORKFLOW: USES_WORKFLOW,
        DEPENDABOT: dependabot(("github-actions", "directory: /")),
        SERVICES: "app:\n  image: python\n  version: \"3.12\"\n",
        PINS_FILE: PINS_TEXT,
    }
    assert found(target, "version.unwatched-pin", files) == [(SERVICES, 3)]


def test_a_moving_tag_is_no_frozen_pin(target):
    files = {"Dockerfile": "FROM python:latest\n", "a/Dockerfile": "FROM python:3.12\n", DEPENDABOT: dependabot(("npm", "directory: /"))}
    assert found(target, "version.unwatched-pin", files) == [("a/Dockerfile", 1)]


def test_a_moving_ref_of_an_action_stays_unwatched(target):
    files = {WORKFLOW: USES_WORKFLOW.replace("@v4", "@main"), DEPENDABOT: dependabot(("npm", "directory: /"))}
    assert found(target, "version.unwatched-pin", files) == [(WORKFLOW, 6)]


def test_a_declared_pin_beside_a_key_of_its_updater_is_watched(target):
    files = {
        DEPENDABOT: dependabot(("npm", "directory: /")),
        SERVICES: "app:\n  version: \"1.2\"\n  update: {type: npm}\nold:\n  version: \"1.2\"\n",
        PINS_FILE: PINS_TEXT.replace("waiver:", "    updater: [update]\nwaiver:"),
    }
    assert found(target, "version.unwatched-pin", files) == [(SERVICES, 5)]


def test_unwatched_pin_names_a_workflow_without_a_github_actions_update(target):
    files = {WORKFLOW: USES_WORKFLOW, DEPENDABOT: dependabot(("docker", "directory: /"))}
    assert found(target, "version.unwatched-pin", files) == [(WORKFLOW, 6)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("FROM python:3.12\nRUN pip install requests==2.32.0\n", [("Dockerfile", 2)]),
        ("FROM python:3.12\nRUN pip3 install -U 'flask[async]==3.0.0' gunicorn\n", [("Dockerfile", 2)]),
        ("FROM python:3.12\nRUN pip install -r requirements.txt\n", []),
        ("FROM python:3.12\n# RUN pip install requests==2.32.0\n", []),
        ("FROM python:3.12\nRUN pip install \\\n    flask \\\n    requests==2.32.0\n", [("Dockerfile", 4)]),
        ("FROM python:3.12\nRUN pip install -r r.txt && echo a==1.0\n", []),
        ("FROM python:3.12\nRUN pip install requests==${VERSION}\n", []),
    ],
    ids=["pinned", "extras", "requirements", "comment", "continued-line", "after-separator", "variable"],
)
def test_dockerfile_pip_pin(target, text, expected):
    assert found(target, "version.dockerfile-pip-pin", {"Dockerfile": text}) == expected
