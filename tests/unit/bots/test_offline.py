from quality.bots.catalogue import CONFIG_DRIFT, MISSING_CONFIG, UNKNOWN_VISIBILITY
from quality.bots.export import render
from quality.bots.offline import Record, has_default_owner, offline_results
from quality.scanning import EMPTY, parse
from tests.unit.bots.support import catalogue

OWNERS = b"# owners\n* @infinito-nexus/maintainers\n"


def results(files: dict, scanning, visibility):
    return offline_results(catalogue(), files.__getitem__, set(files), scanning, visibility)


def exported_files(paths: list) -> dict:
    files = {path: b"x = 1\n" for path in paths}
    for name in ("coderabbit", "dependabot"):
        path, text = render(catalogue(), name, paths)
        files[path] = text.encode("utf-8")
    files[".github/CODEOWNERS"] = OWNERS
    return files


def test_public_repository_without_bot_files_misses_all_three():
    records, uncovered = results({"main.py": b"x = 1\n"}, EMPTY, "public")
    assert records == [
        Record(MISSING_CONFIG, "coderabbit", ".coderabbit.yaml"),
        Record(MISSING_CONFIG, "dependabot", ".github/dependabot.yml"),
        Record(MISSING_CONFIG, "codeowners", ".github/CODEOWNERS"),
    ]
    assert uncovered == []


def test_unknown_visibility_leaves_public_only_bots_not_covered():
    records, uncovered = results({"main.py": b"x = 1\n"}, EMPTY, None)
    assert [record.bot for record in records] == ["dependabot", "codeowners"]
    assert uncovered == [
        (MISSING_CONFIG, "coderabbit", UNKNOWN_VISIBILITY),
        (CONFIG_DRIFT, "coderabbit", UNKNOWN_VISIBILITY),
    ]


def test_private_repository_gets_ai_bots_only_by_opt_in():
    records, uncovered = results({"main.py": b"x = 1\n"}, EMPTY, "private")
    assert [record.bot for record in records] == ["dependabot", "codeowners"]
    assert uncovered == []
    opted = parse(b"tools:\n  coderabbit: {enabled: true, reason: reviewed on our own plan}\n")
    assert [record.bot for record in results({"main.py": b""}, opted, "private")[0]] == [
        "coderabbit",
        "dependabot",
        "codeowners",
    ]


def test_disabled_bot_is_not_covered_instead_of_a_finding():
    scanning = parse(b"tools:\n  dependabot: {enabled: false, reason: renovate keeps the pins}\n")
    records, uncovered = results({"main.py": b"x = 1\n"}, scanning, "public")
    assert "dependabot" not in [record.bot for record in records]
    assert (MISSING_CONFIG, "dependabot", "disabled in .quality/scanning.yml: renovate keeps the pins") in uncovered


def test_exported_files_and_an_owned_codeowners_are_clean():
    files = exported_files(["pyproject.toml", "Dockerfile"])
    assert results(files, EMPTY, "public") == ([], [])


def test_drifted_export_and_ownerless_codeowners_are_reported():
    files = exported_files(["pyproject.toml"])
    files[".github/dependabot.yml"] = b"version: 2\nupdates: []\n"
    files[".github/CODEOWNERS"] = b"/docs/ @writers\n"
    records = results(files, EMPTY, "public")[0]
    assert records == [
        Record(CONFIG_DRIFT, "dependabot", ".github/dependabot.yml"),
        Record(MISSING_CONFIG, "codeowners", ".github/CODEOWNERS"),
    ]


def test_default_owner_needs_an_owner_after_the_star():
    assert has_default_owner(OWNERS)
    assert has_default_owner(b"*   @a  # everyone\n")
    assert not has_default_owner(b"*\n")
    assert not has_default_owner(b"# * @a\n")


def test_last_default_owner_rule_wins_like_on_github():
    assert not has_default_owner(b"* @infinito-nexus/maintainers\n*\n")
    assert has_default_owner(b"*\n* @infinito-nexus/maintainers\n")
    assert has_default_owner(b"* @infinito-nexus/maintainers\n/docs/ @writers\n")
