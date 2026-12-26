import re
from string import punctuation
from urllib.parse import quote, urljoin, urlsplit

NEXT_PAGE = re.compile(r'<([^<>]+)>\s*;\s*rel="?next"?', re.IGNORECASE)
ELSEWHERE = "a next page that lies elsewhere"


def next_query(link: str | None, asked: str, within: str) -> str | None:
    """
    Args:
        link: The Link header of a page of a list.
        asked: Absolute URL of that page.
        within: What the absolute URL of its next page must start with.

    Returns:
        The query of the next page, its blanks, control characters and
        letters beyond ASCII escaped, or None for the last page.

    Raises:
        ValueError: The next page lies elsewhere.
    """
    match = None if link is None else NEXT_PAGE.search(link)
    if match is None:
        return None
    try:
        url = urljoin(asked, match[1])
    except ValueError:
        raise ValueError(ELSEWHERE) from None
    if not url.startswith(within):
        raise ValueError(ELSEWHERE)
    return quote(urlsplit(url).query, safe=punctuation)
