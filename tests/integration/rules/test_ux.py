from tests.integration.support import findings_of_rule

RULES = ("ux.raw-value", "ux.icon-only-control", "ux.symbol-word", "ux.button-states", "ux.control-height", "ux.cli-message")
FILES = {
    "web/app.css": "button {\n  height: 31px;\n  color: #fff;\n}\n",
    "web/page.html": "<button><svg></svg></button>\n<button>Close</button>\n",
    "cli.py": "import sys\n\n\ndef main():\n    print('commit reads the working tree', file=sys.stderr)\n",
}
EXPECTED = {
    "ux.raw-value": [("web/app.css", 3), ("web/app.css", 2)],
    "ux.icon-only-control": [("web/page.html", 1)],
    "ux.symbol-word": [("web/page.html", 2)],
    "ux.button-states": [("web/app.css", 1)],
    "ux.control-height": [("web/app.css", 2)],
    "ux.cli-message": [("cli.py", 5)],
}


def test_staged_check_reports_exactly_one_hit_per_rule_line(target):
    target.write("README.md", "# scratch\n")
    target.commit()
    for path, text in FILES.items():
        target.write(path, text)
    target.stage()
    flags = [item for rule in RULES for item in ("--rule", rule)]
    result = target.check("--staged", "--json", *flags)
    found = {rule: sorted(findings_of_rule(result, rule)) for rule in RULES}
    assert found == {rule: sorted(lines) for rule, lines in EXPECTED.items()}
