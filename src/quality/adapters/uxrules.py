import ast
import html
import re

from quality.gate import code_hit

CONTROLS = r"(?:button|input|select|textarea|\.btn[\w-]*)"
RAW_SIZE = re.compile(r"(?<![\w.-])(?:[1-9]\d*(?:\.\d+)?|0\.\d*[1-9]\d*)px\b")
RAW_COLOR = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b")
CSS_COMMENT = re.compile(r"/\*.*?\*/|^[ \t]*//[^\n]*", re.DOTALL | re.MULTILINE)
CSS_RULE = re.compile(r"(?<![^{};])([^{}@;]+)\{([^{}]*)\}")
DECLARATION = re.compile(r"(?<![\w-])([\w-]+)\s*:\s*([^;]*)")
CONTROL_HEIGHT = re.compile(r"var\(\s*--control-h\s*[,)]")
CONTROL_SELECTOR = re.compile(rf"(?:^|[\s,>+~]){CONTROLS}(?=$|[\s,.:\[#>+~])")
BASE_CONTROL = re.compile(rf"^\s*({CONTROLS})\s*\{{")
BUTTON = re.compile(r"<button\b(?P<attrs>[^>]*)>(?P<body>.*?)</button>", re.DOTALL | re.IGNORECASE)
ICON = re.compile(r"<(?:svg|i|img|use)\b|^[^\w\s<>{}]$", re.IGNORECASE)
LABELLED = re.compile(r"(?<![\w-])(?:aria-label|aria-labelledby|title)\s*=", re.IGNORECASE)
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
    for _selector, body, offset in css_rules(text):
        for declaration in DECLARATION.finditer(body):
            prop, value = declaration.groups()
            if not prop.startswith("--") and (RAW_SIZE.search(value) or RAW_COLOR.search(value)):
                found.append(line_of(text, offset + declaration.start()))
    return sorted(set(found))


def css_rules(text: str) -> list:
    """
    Args:
        text: CSS source.

    Returns:
        A (selector, body, offset of the body) triple for each rule block
        outside an at-rule header, comments blanked so offsets and lines hold.
    """
    blank = CSS_COMMENT.sub(lambda comment: re.sub(r"[^\n]", " ", comment.group()), text)
    return [(rule.group(1), rule.group(2), rule.start(2)) for rule in CSS_RULE.finditer(blank)]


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
        shown = html.unescape(TAG.sub("", body)).strip()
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
        shown = html.unescape(TAG.sub("", body)).strip()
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
        edge = r"(?<![\w-])" if name.startswith(r"\.") else r"(?<![\w.#-])"
        if not (re.search(rf"{edge}{name}:hover\b", text) and re.search(rf"{edge}{name}:focus-visible\b", text)):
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
    for selector, body, offset in css_rules(text):
        if not CONTROL_SELECTOR.search(selector):
            continue
        for declaration in DECLARATION.finditer(body):
            prop, value = declaration.groups()
            if prop == "height" and not CONTROL_HEIGHT.search(value):
                found.append(line_of(text, offset + declaration.start()))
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
        True where it is an error call whose literal message names no next
        step: the first argument, or for `print` the text of all of them.
    """
    if not isinstance(node, ast.Call) or not node.args:
        return False
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
    if name not in ERROR_CALLS and not (name == "print" and to_stderr(node)):
        return False
    message = call_message(node, name)
    return message is not None and not NEXT_STEP.search(message)


def call_message(node, name: str):
    """
    Args:
        node: An error call with at least one argument.
        name: The called function's name.

    Returns:
        Its literal message: for `print` the text of all arguments joined,
        otherwise the first argument; None when a part is no literal.
    """
    if name != "print":
        return message_text(node.args[0])
    parts = [message_text(arg) for arg in node.args]
    return None if None in parts else " ".join(parts)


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
