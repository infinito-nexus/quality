import pytest

from tests.integration.support import findings_of_rule

SHELL_LINT = "coding.shell-lint"
LIBRARY = "#!/bin/bash\n# greet and colour stand in this comment alone\ninstall() {\n  fetch\n  echo \"${MODE}\"\n}\n"
SOURCING = "#!/bin/bash\n. {source}\nfetch() {{ echo canned; }}\nMODE=fast\ninstall\nexit 0\n"


def hits(target, rule: str, files: dict) -> list:
    """
    Args:
        target: Repository the files go into.
        rule: Rule to read.
        files: Path to content.

    Returns:
        The path and line of each finding of that rule on a commit of the
        files.
    """
    for path, text in files.items():
        target.write(path, text)
    target.commit()
    return findings_of_rule(target.check("--all", "--json"), rule)


@pytest.mark.parametrize("source", ["../lib/tool.sh", "lib/tool.sh", '"$HERE/../lib/tool.sh"'])
def test_a_name_the_sourced_script_uses_is_not_reported_unused(target, source):
    files = {"lib/tool.sh": LIBRARY, "check/run.sh": SOURCING.format(source=source)}
    assert hits(target, SHELL_LINT, files) == []


def test_a_name_the_sourced_script_only_defines_or_mentions_is_reported_unused(target):
    library = LIBRARY + "greet() { echo hello; }\ncolour=red\nexport colour\n"
    script = "#!/bin/bash\n. ../lib/tool.sh\ngreet() { echo hi; }\nMODES=many\ninstall\nexit 0\n"
    found = hits(target, SHELL_LINT, {"lib/tool.sh": library, "check/run.sh": script})
    assert found == [("check/run.sh", 3), ("check/run.sh", 4)]


@pytest.mark.parametrize("source", ["./missing.sh", '"$1"', "/etc/os-release"])
def test_an_unused_name_beside_a_source_outside_the_repository_is_reported(target, source):
    found = hits(target, SHELL_LINT, {"lib/tool.sh": LIBRARY, "run.sh": SOURCING.format(source=source)})
    assert {("run.sh", 3), ("run.sh", 4)} <= set(found)
