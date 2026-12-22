import re

from quality.embedded.program import JS_STRING, js_value, line_at, line_starts
from quality.embedded.written import EXEC_BITS, is_program, written_hit

JS_WRITE = re.compile(r"(?<![\w$])(?:[\w$]+\.)*(?:writeFileSync|writeFile|appendFileSync|appendFile)\s*\(")
JS_CHMOD = re.compile(r"(?<![\w$])(?:[\w$]+\.)*(?:chmodSync|chmod)\s*\(")
JS_CONST = re.compile(r"(?:const|let|var)\s+([\w$]+)\s*(?::[^=;]+)?=\s*(" + JS_STRING.pattern + ")", re.DOTALL)
JS_MODE = re.compile(r"""(['"]?)(0o)?([0-9]+)\1""")
JS_OPTION_MODE = re.compile(r"\bmode\s*:\s*([^,}\s]+)")
JS_TEMPLATE_PART = re.compile(r"\$\{[^}]*\}")
JS_NAME = re.compile(r"[\w$]+")
JS_TOKEN = re.compile(r"(?P<string>" + JS_STRING.pattern + r")|//[^\n]*|/\*.*?\*/", re.DOTALL)
NOT_NEWLINE = re.compile(r"[^\n]")
DECLARATION = "function"
OCTAL_DIGITS = frozenset("01234567")
OPENERS = "([{"
CLOSERS = ")]}"


def blank(found) -> str:
    return NOT_NEWLINE.sub(" ", found.group())


def keep_strings(found) -> str:
    return found.group() if found.group("string") is not None else blank(found)


def js_masked(text: str) -> tuple:
    """
    Args:
        text: JavaScript or TypeScript source.

    Returns:
        (code, scan): the source with its comments blanked, and with its
        strings blanked too; both keep every offset and line break.
    """
    return JS_TOKEN.sub(keep_strings, text), JS_TOKEN.sub(blank, text)


def js_args(text: str, pos: int) -> list:
    """
    Args:
        text: JavaScript source, comments blanked.
        pos: Offset just after the opening parenthesis of a call.

    Returns:
        The top-level arguments of the call as stripped source text.
    """
    args = []
    depth = 0
    start = pos
    index = pos
    while index < len(text):
        string = JS_STRING.match(text, index)
        char = text[index]
        if string is not None:
            index = string.end()
            continue
        if char in OPENERS:
            depth += 1
        elif char in CLOSERS and depth:
            depth -= 1
        elif char in CLOSERS or (char == "," and depth == 0):
            args.append(text[start:index].strip())
            start = index + 1
            if char in CLOSERS:
                return args
        index += 1
    return args


def js_constants(text: str) -> dict:
    return {found.group(1): js_value(found.group(2)) for found in JS_CONST.finditer(text)}


def js_text(arg: str, names: dict) -> str | None:
    if JS_STRING.fullmatch(arg):
        return JS_TEMPLATE_PART.sub("", js_value(arg)) if arg.startswith("`") else js_value(arg)
    return names.get(arg)


def js_path_strings(arg: str, names: dict) -> list:
    quoted = [js_value(found.group()) for found in JS_STRING.finditer(arg)]
    return quoted + [names[word] for word in JS_NAME.findall(arg) if word in names]


def js_mode_executable(arg: str) -> bool:
    """
    Args:
        arg: The mode argument as source text.

    Returns:
        Whether the mode sets an execute bit: a `0o` literal, a legacy
        leading-zero literal and a string are octal, a bare number decimal;
        a mode that cannot be read counts as executable.
    """
    found = JS_MODE.fullmatch(arg)
    if found is None:
        return True
    quote, prefix, digits = found.groups()
    octal = bool(quote or prefix) or (len(digits) > 1 and digits.startswith("0"))
    if octal and not OCTAL_DIGITS.issuperset(digits):
        return True
    return bool(int(digits, 8 if octal else 10) & EXEC_BITS)


def js_chmod_keys(code: str, scan: str) -> set:
    keys = set()
    for call in JS_CHMOD.finditer(scan):
        args = js_args(code, call.end())
        if len(args) > 1 and js_mode_executable(args[1]):
            keys.add(args[0])
    return keys


def js_write_executable(args: list) -> bool:
    options = JS_OPTION_MODE.search(args[2]) if len(args) > 2 else None
    return options is not None and js_mode_executable(options.group(1))


def declared(scan: str, pos: int) -> bool:
    return scan[:pos].rstrip().rstrip("*").rstrip().endswith(DECLARATION)


def javascript_written(text: str) -> list:
    """
    Args:
        text: JavaScript or TypeScript source.

    Returns:
        (line, name, lines) per writeFile, writeFileSync, appendFile or
        appendFileSync call outside comments, strings and function
        declarations whose text, a literal or a string constant of the
        module, is a program: see is_program().
    """
    code, scan = js_masked(text)
    found = []
    starts = line_starts(text)
    names = js_constants(code)
    keys = js_chmod_keys(code, scan)
    for call in JS_WRITE.finditer(scan):
        if declared(scan, call.start()):
            continue
        args = js_args(code, call.end())
        content = js_text(args[1], names) if len(args) > 1 else None
        executable = args[0] in keys if args else False
        if content is not None and is_program(content, js_path_strings(args[0], names), executable or js_write_executable(args)):
            found.append(written_hit(line_at(starts, call.start()), content))
    return found
