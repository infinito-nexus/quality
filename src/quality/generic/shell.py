import re

CURL = re.compile(r"(?<![\w-])curl\s+(?:-|http)")
CURL_OUT = re.compile(r"(?:-o|--output)\s+(?!/dev/null\b|-\s)(\S+)|(?:-O\b|--remote-name\b)")
CURL_ALIAS = re.compile(r"^\s*(?:(?:local|readonly|export)\s+)?([A-Za-z_]\w*)=[\"']?[^\"'#]*(?<![\w-])curl\s")
WGET = re.compile(r"(?<![\w-])wget\s+(?:-|http)")
WGET_STDOUT = re.compile(r"-O\s*-|-\w*O-")
COUNTER_LOOP = re.compile(r"^\s*for\s+(?:\w+\s+in(?:\s+\d+)+|\(\(.*\)\))\s*;\s*do\s*$")
BLOCK_OPEN = re.compile(r"(?:^|;)\s*(?:if|case|for|while|until)\b")
BLOCK_CLOSE = re.compile(r"(?:^|;)\s*(?:fi|esac|done)\b")
LOOP_END = re.compile(r"^\s*done\b")
LEAVES_ON_SUCCESS = re.compile(r"&&\s*(?:exit\s+0|break|return(?:\s+0)?)\s*$")
SLEEP = re.compile(r"^\s*sleep\s+\S")


def retried_lines(lines: list) -> set:
    """
    Args:
        lines: The script's lines.

    Returns:
        The 1-based numbers of the lines that sit directly in the body of a
        literal counter loop, leave the loop on success and are followed by
        a `sleep` directly in the same body.
    """
    retried = set()
    for header, line in enumerate(lines):
        if not COUNTER_LOOP.search(line):
            continue
        depth = 0
        leaving = []
        for number in range(header + 1, len(lines)):
            body = lines[number]
            if depth == 0 and LOOP_END.search(body):
                break
            if depth == 0 and LEAVES_ON_SUCCESS.search(body):
                leaving.append(number + 1)
            elif depth == 0 and SLEEP.search(body):
                retried.update(leaving)
            depth += len(BLOCK_OPEN.findall(body)) - len(BLOCK_CLOSE.findall(body))
    return retried


def curl_aliases(lines: list) -> dict:
    """
    Args:
        lines: The script's lines.

    Returns:
        Each variable the script assigns a curl command to, mapped to
        whether its definition carries --retry-all-errors.
    """
    aliases = {}
    for line in lines:
        match = CURL_ALIAS.search(line)
        if match:
            aliases[match.group(1)] = "--retry-all-errors" in line
    return aliases


def alias_call(line: str, aliases: dict) -> bool | None:
    """
    Args:
        line: One script line.
        aliases: curl_aliases() of the script.

    Returns:
        None where the line calls no curl alias, else whether that alias's
        definition carries --retry-all-errors.
    """
    for name, retries in aliases.items():
        if re.search(rf"\$(?:\{{{name}\}}|{name}(?!\w))", line):
            return retries
    return None


def download_no_retry(text: str) -> list:
    """
    Args:
        text: A shell script.

    Returns:
        The line of each curl or wget download without native retries and
        outside a bounded retry loop: curl writing to a real file without
        --retry-all-errors, wget writing to a file or fetching a URL
        without --tries=. A probe to /dev/null or stdout is none.
    """
    lines = text.splitlines()
    retried = retried_lines(lines)
    aliases = curl_aliases(lines)
    return [number for number, line in enumerate(lines, start=1) if number not in retried and unretried(line, aliases)]


def unretried(line: str, aliases: dict) -> bool:
    """
    Args:
        line: One script line.
        aliases: curl_aliases() of the script.

    Returns:
        Whether the line downloads with curl or wget without native retries.
    """
    alias_retries = alias_call(line, aliases)
    curl_download = (CURL.search(line) or alias_retries is not None) and CURL_OUT.search(line)
    curl_retries = "--retry-all-errors" in line or bool(alias_retries)
    wget_download = WGET.search(line) and not WGET_STDOUT.search(line)
    wget_retries = "--tries=" in line or "-t " in line
    return bool((curl_download and not curl_retries) or (wget_download and not wget_retries))
