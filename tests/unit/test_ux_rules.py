import pytest

from quality.adapters.uxrules import UX_BUILTINS
from tests.unit.deep.support import bound_of, snapshot_of

CASES = {
    "ux.raw-value": (
        "css", "app.css", "ux-raw-value",
        ":root {\n  --gap: 8px;\n  --ink: #112233;\n}\n.card {\n  padding: 12px;\n  color: #fff;\n}\n@media (min-width: 600px) {\n}\n.ok {\n  padding: var(--gap);\n  margin: 0px;\n}\n",
        [6, 7],
        ".ok {\n  padding: var(--gap);\n  color: var(--ink);\n}\n",
    ),
    "ux.icon-only-control": (
        "html", "page.html", "ux-icon-only",
        '<div>\n<button class="x"><svg viewBox="0 0 1 1"></svg></button>\n<button\n  class="y">&#215;</button>\n</div>\n',
        [2],
        '<button aria-label="Close"><svg></svg></button>\n<button title="Close"><svg></svg></button>\n<button>Close now</button>\n',
    ),
    "ux.symbol-word": (
        "html", "page.html", "ux-symbol-word",
        "<p></p>\n<button>Close</button>\n<button><svg></svg>Delete</button>\n",
        [2],
        "<button>Publish release</button>\n<button><svg></svg></button>\n",
    ),
    "ux.button-states": (
        "css", "app.css", "ux-button-states",
        "button {\n  color: red;\n}\nbutton:hover {\n  color: blue;\n}\n",
        [1],
        "button {\n  color: red;\n}\nbutton:hover {\n}\nbutton:focus-visible {\n}\n",
    ),
    "ux.control-height": (
        "css", "app.css", "ux-control-height",
        ".card {\n  height: 10px;\n}\nbutton.small,\ninput {\n  height: var(--control-h);\n}\nselect {\n  height: 31px;\n}\n",
        [9],
        ".card {\n  height: 10px;\n}\nbutton {\n  height: var(--control-h);\n}\n",
    ),
    "ux.cli-message": (
        "python", "cli.py", "ux-cli-message",
        "import sys\n\n\ndef main(parser):\n    print('commit reads the working tree', file=sys.stderr)\n    parser.error('bad input')\n    parser.error('--fix is not a number; pass a value from 0 to 100')\n    print('done')\n",
        [5, 6],
        "import sys\n\n\ndef main(parser):\n    print('done')\n    parser.error('--fix is not a number; pass a value from 0 to 100')\n",
    ),
}


def lines_reported(tmp_path, rule: str, source: str) -> list:
    """
    Args:
        tmp_path: Folder the snapshot is written to.
        rule: A key of CASES.
        source: Content of the case's file.

    Returns:
        The lines the rule's builtin reports in it.
    """
    kind, path, builtin, *_ = CASES[rule]
    hits = UX_BUILTINS[builtin](bound_of(rule, "builtin", {path: kind}), snapshot_of(tmp_path, {path: source}))
    return [hit.line for hit in hits]


@pytest.mark.parametrize("rule", sorted(CASES))
def test_the_synthetic_hit_is_reported_on_its_lines(tmp_path, rule):
    assert lines_reported(tmp_path, rule, CASES[rule][3]) == CASES[rule][4]


@pytest.mark.parametrize("rule", sorted(CASES))
def test_the_control_is_silent(tmp_path, rule):
    assert lines_reported(tmp_path, rule, CASES[rule][5]) == []
