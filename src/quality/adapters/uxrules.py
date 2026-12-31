import ast
import bisect
import html
import re
from collections import deque

from quality.adapters.pyprogram import parameters
from quality.gate import code_hit
from quality.generic.python import parsed

CONTROLS = r"(?:button|input|select|textarea|\.btn[\w-]*)"
RAW_SIZE = re.compile(r"(?<![\w.-])(?:[1-9]\d*(?:\.\d+)?|0\.\d*[1-9]\d*)px\b")
RAW_COLOR = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b")
CSS_COMMENT = re.compile(r"/\*.*?\*/|^[ \t]*//[^\n]*", re.DOTALL | re.MULTILINE)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
COLOR_NAMES = (
    "aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse chocolate coral "
    "cornflowerblue cornsilk crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange "
    "darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey "
    "dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred "
    "indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray lightgreen lightgrey "
    "lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta maroon "
    "mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue "
    "mintcream mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen paleturquoise palevioletred "
    "papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna "
    "silver skyblue slateblue slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow "
    "yellowgreen"
)
NAMED_COLOR = re.compile(r"(?<![\w#./-])(?:" + "|".join(sorted(COLOR_NAMES.split(), key=len, reverse=True)) + r")(?![\w./-])", re.IGNORECASE)
FUNCTION_COLOR = re.compile(r"(?<![\w-])(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\((?![^)]*var\()", re.IGNORECASE)
COLOR_PROPERTY = re.compile(r"color|background|border|outline|fill|stroke|shadow|decoration")
DECLARATION = re.compile(r"(?<![\w-])([\w-]+)\s*:\s*([^;]*)")
CONTROL_HEIGHT = re.compile(r"var\(\s*--control-h\s*[,)]")
CONTROL_SUBJECT = re.compile(rf"{CONTROLS}(?=$|[.:\[#])")
BASE_CONTROL = re.compile(rf"^\s*({CONTROLS})\s*\{{")
BUTTON = re.compile(r"<button\b(?P<attrs>[^>]*)>(?P<body>.*?)</button>", re.DOTALL | re.IGNORECASE)
ICON = re.compile(r"<(?:svg|i|img|use)\b|^[^\w\s<>{}]$", re.IGNORECASE)
LABELLED = re.compile(r"""(?<![\w-])(?:aria-label|aria-labelledby|title)\s*=\s*(?:"[^"]*\S[^"]*"|'[^']*\S[^']*'|[^\s"'>=]+)""", re.IGNORECASE)
TAG = re.compile(r"<[^>]*>")
SYMBOL_WORDS = frozenset({"add", "back", "close", "delete", "edit", "menu", "next", "refresh", "remove", "save", "search", "settings"})
NEXT_STEP = re.compile(
    r"\b(?:run|use|set|pass|add|remove|check|try|see|fix|install|retry|instead|needs?|expected|must|should|only|one of|read|open|choose|give|name)\b",
    re.IGNORECASE,
)
ERROR_CALLS = frozenset({"error", "exit", "SystemExit"})
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
LABEL = re.compile(r"[\w.-]+: ")


def rows_of(text: str, offsets: list) -> list:
    """
    Args:
        text: A source.
        offsets: Offsets in it.

    Returns:
        The line of each offset.
    """
    starts = [found.end() for found in re.finditer("\n", text)]
    return [bisect.bisect_right(starts, offset) + 1 for offset in offsets]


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
            start = offset + declaration.start(2)
            found += [start + position for position in raw_offsets(prop, value)]
    return sorted(set(rows_of(text, found)))


def raw_offsets(prop: str, value: str) -> list:
    """
    Args:
        prop: A declaration's property.
        value: Its value.

    Returns:
        The offset in the value of each pixel size above 0 and colour
        literal, a named or functional colour counting in a property that
        holds colours; none for a custom property.
    """
    if prop.startswith("--"):
        return []
    patterns = [RAW_SIZE, RAW_COLOR]
    if COLOR_PROPERTY.search(prop):
        patterns += [NAMED_COLOR, FUNCTION_COLOR]
    return [found.start() for pattern in patterns for found in pattern.finditer(value)]


def blanked(text: str, comment) -> str:
    """
    Args:
        text: Source text.
        comment: Compiled pattern of a comment.

    Returns:
        The text with every comment replaced by spaces, newlines kept, so
        offsets and lines hold.
    """
    return comment.sub(lambda found: re.sub(r"[^\n]", " ", found.group()), text)


def css_rules(text: str) -> list:
    """
    Args:
        text: CSS source.

    Returns:
        A (selector, body, offset of the body) triple for each rule block
        outside an at-rule header in source order, comments and nested
        blocks blanked out of each body with offsets kept.
    """
    blank = blanked(text, CSS_COMMENT)
    stack, rules, mark = [], [], 0
    for index, char in enumerate(blank):
        if char == "{":
            stack.append((blank[mark:index], mark, index + 1, []))
            mark = index + 1
        elif char == "}" and stack:
            header, begin, opened, nested = stack.pop()
            body = blank[opened:index]
            for first, last in nested:
                body = body[: first - opened] + re.sub(r"[^\n]", " ", blank[first:last]) + body[last - opened :]
            if not header.lstrip().startswith("@"):
                rules.append((header, body, opened))
            if stack:
                stack[-1][3].append((begin, index + 1))
            mark = index + 1
        elif char == ";":
            mark = index + 1
    return sorted(rules, key=lambda rule: rule[2])


def icon_only_controls(text: str) -> list:
    """
    Args:
        text: Markup source.

    Returns:
        The line of each button whose content is an icon or one symbol and
        that has neither `aria-label` nor `title`.
    """
    found = []
    text = blanked(text, HTML_COMMENT)
    for match, body, shown in buttons(text):
        if shown and not ICON.fullmatch(shown):
            continue
        icon = ICON.search(body)
        if (icon or ICON.fullmatch(shown)) and not LABELLED.search(match.group("attrs")):
            found.append(match.start("body") + (icon.start() if icon else shown_offset(body)))
    return rows_of(text, found)


def buttons(text: str) -> list:
    """
    Args:
        text: Markup source, comments blanked.

    Returns:
        A (match, body, shown text) triple for each button, the shown text
        being its content without tags, entities decoded and stripped.
    """
    return [(match, match.group("body"), html.unescape(TAG.sub("", match.group("body"))).strip()) for match in BUTTON.finditer(text)]


def shown_offset(body: str) -> int:
    """
    Args:
        body: The markup between a button's tags.

    Returns:
        The offset in it of the first character a user reads, tags skipped.
    """
    plain = TAG.sub(lambda tag: " " * len(tag.group()), body)
    return len(plain) - len(plain.lstrip())


def worded_controls(text: str) -> list:
    """
    Args:
        text: Markup source.

    Returns:
        The line of each button that shows one word a symbol serves and no icon.
    """
    text = blanked(text, HTML_COMMENT)
    found = [
        match.start("body") + shown_offset(body)
        for match, body, shown in buttons(text)
        if shown.lower() in SYMBOL_WORDS and not ICON.search(body)
    ]
    return rows_of(text, found)


def stateless_buttons(text: str) -> list:
    """
    Args:
        text: CSS source.

    Returns:
        The line of each plain `button` or `.btn*` rule whose selector has
        no `:hover` or no `:focus-visible` rule anywhere in the file.
    """
    found = []
    text = blanked(text, CSS_COMMENT)
    for row, line in enumerate(text.splitlines(), start=1):
        base = BASE_CONTROL.match(line)
        if base is None or not base.group(1).startswith(("button", ".btn")):
            continue
        name = re.escape(base.group(1))
        edge = r"(?<![\w-])" if name.startswith(r"\.") else r"(?<![\w.#-])"
        if not (re.search(rf"{edge}{name}:hover\b", text) and re.search(rf"{edge}{name}:focus-visible\b", text)):
            found.append(row)
    return found


def control_subject(selector: str) -> bool:
    """
    Args:
        selector: A rule's selector list.

    Returns:
        True where the last compound selector of one of its parts, the
        element that receives the declarations, is a control.
    """
    subjects = (re.split(r"[\s>+~]+", part.strip())[-1] for part in selector.split(","))
    return any(CONTROL_SUBJECT.match(subject) for subject in subjects)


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
        if not control_subject(selector):
            continue
        for declaration in DECLARATION.finditer(body):
            prop, value = declaration.groups()
            if prop == "height" and not CONTROL_HEIGHT.search(value):
                found.append(offset + declaration.start())
    return rows_of(text, found)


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


def is_stderr(node) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "stderr" and isinstance(node.value, ast.Name) and node.value.id == "sys"


def to_stderr(call) -> bool:
    return any(item.arg == "file" and is_stderr(item.value) for item in call.keywords)


def vague_messages(text: str) -> list:
    """
    Args:
        text: Python source.

    Returns:
        The line of each error message literal of `parser.error`, `exit`,
        `SystemExit` or a print to `sys.stderr` that names no next step.
    """
    tree = parsed(text)
    return [] if tree is None else [message_line(node) for node, names in placed(tree) if vague(node, names)]


def placed(tree):
    """
    Args:
        tree: A parsed file.

    Returns:
        Each node of it, level by level, with the parameters of the
        innermost function around it.
    """
    waiting = deque([(tree, frozenset())])
    while waiting:
        node, names = waiting.popleft()
        yield node, names
        inner = frozenset(parameters(node)) if isinstance(node, FUNCTIONS) else names
        waiting.extend((child, inner) for child in ast.iter_child_nodes(node))


def handed_on(node, names) -> bool:
    """
    Args:
        node: An argument of a print.
        names: Parameters of the function around it.

    Returns:
        True where it is an f-string of a label such as `tool: ` and one of
        the parameters, a message the caller wrote.
    """
    if not isinstance(node, ast.JoinedStr) or len(node.values) != 2:
        return False
    label, message = node.values
    value = getattr(message, "value", None)
    return isinstance(label, ast.Constant) and bool(LABEL.fullmatch(label.value)) and isinstance(value, ast.Name) and value.id in names


def message_line(node) -> int:
    """
    Args:
        node: An error call that vague() accepts.

    Returns:
        The line of its message literal: the last argument of a `print`,
        else the first argument.
    """
    func = node.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
    return (node.args[-1] if name == "print" else node.args[0]).lineno


def vague(node, names) -> bool:
    """
    Args:
        node: Any syntax node.
        names: Parameters of the function around it.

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
    message = call_message(node, name, names)
    return message is not None and not NEXT_STEP.search(message)


def call_message(node, name: str, names):
    """
    Args:
        node: An error call with at least one argument.
        name: The called function's name.
        names: Parameters of the function around it.

    Returns:
        Its literal message: for `print` the text of all arguments joined,
        otherwise the first argument; None when a part is no literal, or a
        message of the caller that handed_on() finds.
    """
    if name != "print":
        return message_text(node.args[0])
    parts = [None if handed_on(arg, names) else message_text(arg) for arg in node.args]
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
