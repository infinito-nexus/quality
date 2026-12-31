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
        [2, 4],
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


EDGES = {
    "a custom property on the selector line": ("ux.raw-value", ":root { --gap: 8px; }\n", []),
    "a selector that spells a colour": ("ux.raw-value", "#abc { color: var(--ink); }\n", []),
    "a size beside a selector on one line": ("ux.raw-value", ".a { padding: 12px; }\n", [1]),
    "a value after a comment": ("ux.raw-value", "/* 12px */\n.a {\n  /* #fff */\n  color: #fff;\n}\n", [4]),
    "a data attribute is no name": ("ux.icon-only-control", '<button data-title="x"><svg></svg></button>\n', [1]),
    "a title attribute names it": ("ux.icon-only-control", '<button title="x"><svg></svg></button>\n', []),
    "a symbol spelled as a reference": ("ux.icon-only-control", "<button>&#215;</button>\n", [1]),
    "a suffix of a class is no button state": ("ux.button-states", "button {\n}\n.otherbutton:hover {\n}\n.otherbutton:focus-visible {\n}\n", [1]),
    "both states of the button": ("ux.button-states", "button {\n}\nbutton:hover {\n}\na button:focus-visible {\n}\n", []),
    "a height on the selector line": ("ux.control-height", "button { height: 31px; }\n", [1]),
    "another custom property as height": ("ux.control-height", "button {\n  height: var(--control-h-small);\n}\n", [2]),
    "the shared height with a fallback": ("ux.control-height", "button {\n  height: var(--control-h, 2rem);\n}\n", []),
    "a named colour": ("ux.raw-value", ".card {\n  color: red;\n}\n", [2]),
    "a functional colour": ("ux.raw-value", ".card {\n  color: rgb(255, 0, 0);\n}\n", [2]),
    "a functional colour built from a token": ("ux.raw-value", ".card {\n  color: rgb(var(--ink-rgb) / 50%);\n}\n", []),
    "a custom property named after a colour": ("ux.raw-value", ".card {\n  color: var(--red);\n  border: 0 solid var(--red);\n}\n", []),
    "a colour word in a property that holds none": ("ux.raw-value", ".card {\n  font-family: Tan;\n}\n", []),
    "a size of the outer rule of a nested block": ("ux.raw-value", ".card {\n  padding: 12px;\n  .child {\n    color: var(--ink);\n  }\n}\n", [2]),
    "a colour of the nested block": ("ux.raw-value", ".card {\n  padding: var(--gap);\n  .child {\n    color: #fff;\n  }\n}\n", [4]),
    "a size inside an at-rule header block": ("ux.raw-value", "@media (min-width: 600px) {\n  .a {\n    padding: 12px;\n  }\n}\n", [3]),
    "the line of the value in a multiline declaration": ("ux.raw-value", ".card {\n  padding:\n    12px;\n}\n", [3]),
    "a height of the outer control rule of a nested block": ("ux.control-height", "button {\n  height: 31px;\n  .x {\n    color: var(--ink);\n  }\n}\n", [2]),
    "a height of an svg inside a button": ("ux.control-height", "button svg {\n  height: var(--icon-h);\n}\n", []),
    "a height of a child combinator subject that is no control": ("ux.control-height", "button > span {\n  height: 10px;\n}\n", []),
    "a height of a class variant of a control": ("ux.control-height", "button.small {\n  height: 10px;\n}\n", [2]),
    "a height of a control inside a card": ("ux.control-height", ".card button {\n  height: 10px;\n}\n", [2]),
    "a commented button": ("ux.symbol-word", "<!-- <button>Close</button> -->\n", []),
    "a commented icon button": ("ux.icon-only-control", "<!-- <button><svg></svg></button> -->\n", []),
    "a button after a multiline comment": ("ux.symbol-word", "<!--\n<button>Close</button>\n-->\n<button>Close</button>\n", [4]),
    "an empty aria-label is no name": ("ux.icon-only-control", '<button aria-label=""><svg></svg></button>\n', [1]),
    "an empty title is no name": ("ux.icon-only-control", "<button title=''><svg></svg></button>\n", [1]),
    "a blank aria-labelledby is no name": ("ux.icon-only-control", '<button aria-labelledby="  "><svg></svg></button>\n', [1]),
    "an unquoted aria-labelledby names it": ("ux.icon-only-control", "<button aria-labelledby=heading><svg></svg></button>\n", []),
    "a word on a later line of the button": ("ux.symbol-word", '<button\n  class="a">\n  Close\n</button>\n', [3]),
    "an icon on a later line of the button": ("ux.icon-only-control", '<button\n  class="a">\n  <svg></svg>\n</button>\n', [3]),
    "states only in a comment": ("ux.button-states", "button {\n}\n/* button:hover {} button:focus-visible {} */\n", [1]),
    "states beside a comment": ("ux.button-states", "button {\n}\n/* old */\nbutton:hover {\n}\nbutton:focus-visible {\n}\n", []),
    "a multiline error call reports the message line": ("ux.cli-message", "def main(parser):\n    parser.error(\n        'bad input'\n    )\n", [3]),
    "a multiline print reports its last argument": ("ux.cli-message", "import sys\nprint(\n    'Invalid configuration.',\n    'Stopped.',\n    file=sys.stderr,\n)\n", [4]),
    "a print whose later argument names the step": ("ux.cli-message", "import sys\nprint('Invalid configuration.', 'Run tool --init.', file=sys.stderr)\n", []),
    "a helper that prints the message of its caller": ("ux.cli-message", "import sys\ndef fail(text):\n    print(f'tool: {text}', file=sys.stderr)\n", []),
    "a label before a name of the module": ("ux.cli-message", "import sys\ntext = 'x'\nprint(f'tool: {text}', file=sys.stderr)\n", [3]),
    "a sentence around a parameter": ("ux.cli-message", "import sys\ndef fail(text):\n    print(f'cannot load {text}', file=sys.stderr)\n", [3]),
    "a helper that prints a literal": ("ux.cli-message", "import sys\ndef fail(text):\n    print('tool: stopped', file=sys.stderr)\n", [3]),
    "a print of two vague parts": ("ux.cli-message", "import sys\nprint('Invalid configuration.', 'Stopped.', file=sys.stderr)\n", [2]),
}


@pytest.mark.parametrize("name", sorted(EDGES))
def test_an_edge_is_reported_on_exactly_its_lines(tmp_path, name):
    rule, source, expected = EDGES[name]
    assert lines_reported(tmp_path, rule, source) == expected


@pytest.mark.parametrize("rule", sorted(CASES))
def test_the_synthetic_hit_is_reported_on_its_lines(tmp_path, rule):
    assert lines_reported(tmp_path, rule, CASES[rule][3]) == CASES[rule][4]


@pytest.mark.parametrize("rule", sorted(CASES))
def test_the_control_is_silent(tmp_path, rule):
    assert lines_reported(tmp_path, rule, CASES[rule][5]) == []
