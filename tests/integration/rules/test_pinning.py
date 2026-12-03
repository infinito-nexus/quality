from tests.integration.support import findings_of_rule, report

RULE = "test.value-pinning"
PATH = "tests/test_caps.py"
MODULE = (
    "import json\n"
    "from pathlib import Path\n"
    "\n"
    "ROOT = Path(__file__).resolve().parents[1]\n"
    "\n"
    "\n"
    "def test_wordpress_caps_its_first_row_at_three():\n"
    "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
    "    assert caps['web-app-wordpress'] == [3, 1]\n"
    "\n"
    "\n"
    "def test_every_role_folder_declares_caps():\n"
    "    caps = json.loads((ROOT / 'caps.json').read_text())\n"
    "    roles = sorted(path.name for path in (ROOT / 'roles').iterdir())\n"
    "    assert sorted(caps) == roles\n"
)
WAIVER = "# nocheck: test.value-pinning -- the release notes quote this cap\n"


def write_repository(target, module: str) -> None:
    target.write("caps.json", '{"web-app-wordpress": [3, 1]}\n')
    target.write("roles/web-app-wordpress/README.md", "# WordPress\n")
    target.write(PATH, module)
    target.commit()


def test_only_the_value_pinning_test_is_reported(target):
    write_repository(target, MODULE)
    result = target.check("--all", "--json", "--rule", RULE)
    assert findings_of_rule(result, RULE) == [(PATH, 7)]


def test_a_nocheck_above_the_test_is_refused_and_leaves_the_finding(target):
    write_repository(target, MODULE.replace("def test_wordpress", f"{WAIVER}def test_wordpress"))
    result = target.check("--all", "--json", "--rule", RULE)
    assert findings_of_rule(result, RULE) == [(PATH, 8)]
    assert findings_of_rule(result, "clean.refused-waiver") == [(PATH, 7)]
    assert report(result)["nocheck"] == []
