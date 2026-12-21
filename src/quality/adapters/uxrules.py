import ast
import re

from quality.gate import code_hit

CONTROLS = r"(?:button|input|select|textarea|\.btn[\w-]*)"
RAW_SIZE = re.compile(r"(?<![\w.-])(?:[1-9]\d*(?:\.\d+)?|0\.\d*[1-9]\d*)px\b")
RAW_COLOR = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b")
SELECTOR_LINE = re.compile(r"^\s*([^{}@/][^{}]*)\{")
HEIGHT = re.compile(r"^\s*height\s*:\s*([^;}]+)")
CONTROL_SELECTOR = re.compile(rf"(?:^|[\s,>+~]){CONTROLS}(?=$|[\s,.:\[#>+~])")
BASE_CONTROL = re.compile(rf"^\s*({CONTROLS})\s*\{{")
BUTTON = re.compile(r"<button\b(?P<attrs>[^>]*)>(?P<body>.*?)</button>", re.DOTALL | re.IGNORECASE)
ICON = re.compile(r"<(?:svg|i|img|use)\b|^[^\w\s<>{}]$", re.IGNORECASE)
LABELLED = re.compile(r"\b(?:aria-label|aria-labelledby|title)\s*=", re.IGNORECASE)
TAG = re.compile(r"<[^>]*>")
SYMBOL_WORDS = frozenset({"add", "back", "close", "delete", "edit", "menu", "next", "refresh", "remove", "save", "search", "settings"})
NEXT_STEP = re.compile(
    r"\b(?:run|use|set|pass|add|remove|check|try|see|fix|install|retry|instead|needs?|expected|must|should|only|one of|read|open|choose|give|name)\b",
    re.IGNORECASE,
)
ERROR_CALLS = frozenset({"error", "exit", "SystemExit"})


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def raw_values(text: str) -> list:
    """
    Args:
        text: CSS source.

    Returns:
        The line of each declaration holding a pixel size above 0 or a colour
        literal; a custom-property definition and an at-rule, which state
        the design tokens and breakpoints, are left out.
    """
    found = []
    for row, line in enumerate(text.splitlines(), start=1):
        stripped = line.strip()
        if stripped.startswith(("--", "@", "/*", "*", "//")):
            continue
        if RAW_SIZE.search(stripped) or RAW_COLOR.search(stripped):
            found.append(row)
    return found


def icon_only_controls(text: str) -> list:
    """
    Args:
        text: Markup source.

    Returns:
        The line of each button whose content is an icon or one symbol and
        that has neither `aria-label` nor `title`.
    """
    found = []
    for match in BUTTON.finditer(text):
        body = match.group("body")
        shown = TAG.sub("", body).strip()
        if shown and not ICON.fullmatch(shown):
            continue
        if (ICON.search(body) or ICON.fullmatch(shown)) and not LABELLED.search(match.group("attrs")):
            found.append(line_of(text, match.start()))
    return found


def worded_controls(text: str) -> list:
    """
    Args:
        text: Markup source.

    Returns:
        The line of each button that shows one word a symbol serves and no icon.
    """
    found = []
    for match in BUTTON.finditer(text):
        body = match.group("body")
        shown = TAG.sub("", body).strip()
        if shown.lower() in SYMBOL_WORDS and not ICON.search(body):
            found.append(line_of(text, match.start()))
    return found


def stateless_buttons(text: str) -> list:
    """
    Args:
        text: CSS source.

    Returns:
        The line of each plain `button` or `.btn*` rule whose selector has
        no `:hover` or no `:focus-visible` rule anywhere in the file.
    """
    found = []
    for row, line in enumerate(text.splitlines(), start=1):
        base = BASE_CONTROL.match(line)
        if base is None or not base.group(1).startswith(("button", ".btn")):
            continue
        name = re.escape(base.group(1))
        if not (re.search(rf"{name}:hover\b", text) and re.search(rf"{name}:focus-visible\b", text)):
            found.append(row)
    return found


def uneven_heights(text: str) -> list:
    """
    Args:
        text: CSS source.

    Returns:
        The line of each `height` declaration of a control rule that is not
        `var(--control-h)`.
    """
    found = []
    inside = False
    for row, line in enumerate(text.splitlines(), start=1):
        opened = SELECTOR_LINE.match(line)
        if opened is not None:
            inside = bool(CONTROL_SELECTOR.search(opened.group(1)))
        height = HEIGHT.match(line)
        if inside and height is not None and "--control-h" not in height.group(1):
            found.append(row)
        if "}" in line:
            inside = False
    return found


def message_text(node) -> str | None:
    """
    Args:
        node: An expression.

    Returns:
        The literal text of a string or f-string, a placeholder as `x`; None
        for anything else.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(part.value if isinstance(part, ast.Constant) else "x" for part in node.values)
    return None


def to_stderr(call) -> bool:
    return any(item.arg == "file" and ast.unparse(item.value) == "sys.stderr" for item in call.keywords)


def vague_messages(text: str) -> list:
    """
    Args:
        text: Python source.

    Returns:
        The line of each error message literal of `parser.error`, `exit`,
        `SystemExit` or a print to `sys.stderr` that names no next step.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    return [node.lineno for node in ast.walk(tree) if vague(node)]


def vague(node) -> bool:
    """
    Args:
        node: Any syntax node.

    Returns:
        True where it is an error call whose first argument is a literal
        message naming no next step.
    """
    if not isinstance(node, ast.Call) or not node.args:
        return False
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
    if name not in ERROR_CALLS and not (name == "print" and to_stderr(node)):
        return False
    message = message_text(node.args[0])
    return message is not None and not NEXT_STEP.search(message)


def lines_of(finder):
    """
    Args:
        finder: Takes source text, returns the lines it reports.

    Returns:
        A builtin giving one finding per such line of each file of the rule.
    """

    def check(item, snapshot) -> list:
        hits = []
        for path in item.files:
            data = snapshot.text(path)
            text = "" if data is None else data.decode("utf-8", "replace")
            hits += [code_hit(item.binding.rule, path, row, "", snapshot) for row in finder(text)]
        return hits

    return check


UX_BUILTINS = {
    "ux-raw-value": lines_of(raw_values),
    "ux-icon-only": lines_of(icon_only_controls),
    "ux-symbol-word": lines_of(worded_controls),
    "ux-button-states": lines_of(stateless_buttons),
    "ux-control-height": lines_of(uneven_heights),
    "ux-cli-message": lines_of(vague_messages),
}
