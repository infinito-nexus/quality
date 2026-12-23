"""
The browser side of check.py: it opens each page of a folder without network
and measures it out of the page's reach.

Environment:
    QUALITY_AXE: axe.min.js of axe-core.
"""

import asyncio
import json
import mimetypes
import os
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

HOST = "page.invalid"
VIEWPORT = {"width": 1280, "height": 800}
PICTURE_SIDE = 8000
PAGE_SECONDS = 20
PIXEL_RATIO = 2
AXE_RUN = "axe.run(document, {resultTypes: ['violations']})"
WORLD = "quality"
LAYOUT = Path(__file__).with_name("layout.js")
LOOPBACK = "lo"
UNKNOWN_TYPE = "application/octet-stream"


def interfaces() -> set:
    lines = Path("/proc/self/net/dev").read_text(encoding="ascii").splitlines()
    return {line.partition(":")[0].strip() for line in lines if ":" in line}


def leave_network() -> None:
    """
    Raises:
        OSError: The kernel allows this user no network namespace of its own
            and the machine has more than the loopback.
    """
    try:
        own_namespace(os.geteuid(), os.getegid())
    except OSError:
        if not interfaces() <= {LOOPBACK}:
            raise


def own_namespace(user: int, group: int) -> None:
    """
    Args:
        user: The calling user, who stays the same inside, so that the
            browser can build its own sandbox there.
        group: The group of that user.
    """
    if user == 0:
        os.unshare(os.CLONE_NEWNET)
        return
    os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNET)
    for name, content in (("setgroups", "deny"), ("uid_map", f"{user} {user} 1"), ("gid_map", f"{group} {group} 1")):
        Path("/proc/self", name).write_text(content, encoding="ascii")


def pages_of(folder: Path | None) -> list:
    return [] if folder is None else sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*.html") if path.is_file())


class Site:
    def __init__(self, folder: Path):
        """
        Args:
            folder: The folder served as the root of the site.
        """
        self.folder = folder.resolve()
        self.refused = set()
        self.opened = False

    def file_of(self, url: str) -> Path | None:
        """
        Args:
            url: What the page asks for.

        Returns:
            The file of the folder behind it, or None for another host and
            for a path that is no file inside the folder.
        """
        parts = urlsplit(url)
        try:
            path = (self.folder / unquote(parts.path).lstrip("/")).resolve()
            inside = parts.hostname == HOST and path.is_relative_to(self.folder)
            return path if inside and path.is_file() else None
        except (OSError, ValueError):
            return None

    def leaves(self, request) -> bool:
        """
        Args:
            request: A request of the page.

        Returns:
            True when the page would put another one in its place or open a
            new tab, so that something else is judged under its name.
        """
        from playwright.async_api import Error

        if not request.is_navigation_request():
            return False
        try:
            nested = request.frame.parent_frame is not None
        except Error:
            return True
        first, self.opened = not self.opened, self.opened or not nested
        return not nested and not first

    async def answer(self, route) -> None:
        path = None if self.leaves(route.request) else self.file_of(route.request.url)
        if path is None:
            self.refused.add(route.request.url)
            await route.abort("aborted")
            return
        kind, _encoding = mimetypes.guess_type(path.name)
        await route.fulfill(body=path.read_bytes(), content_type=UNKNOWN_TYPE if kind is None else kind)


class Judge:
    def __init__(self, session):
        """
        Args:
            session: DevTools session of the tab. The scripts run in a world
                of their own, where the page can neither see nor replace
                what they use.
        """
        self.session = session
        self.document = self.world = None

    async def main_document(self) -> tuple:
        frame = (await self.session.send("Page.getFrameTree"))["frameTree"]["frame"]
        return frame["id"], frame["loaderId"], urlsplit(frame["url"]).hostname

    async def enter(self) -> None:
        self.document = await self.main_document()
        frame, _loader, _host = self.document
        self.world = (await self.session.send("Page.createIsolatedWorld", {"frameId": frame, "worldName": WORLD}))["executionContextId"]

    async def run(self, script: str):
        """
        Args:
            script: A JavaScript expression.

        Returns:
            Its value, awaited.

        Raises:
            Unjudged: It fails.
        """
        wanted = {"expression": script, "contextId": self.world, "awaitPromise": True, "returnByValue": True}
        answer = await self.session.send("Runtime.evaluate", wanted)
        if "exceptionDetails" in answer:
            raise Unjudged(f"the measurement failed: {answer['exceptionDetails']['text']}")
        return answer["result"].get("value")

    async def leave(self) -> None:
        """
        Raises:
            Unjudged: The tab no longer shows the page it was entered on.
        """
        if self.document != await self.main_document() or self.document[2] != HOST:
            raise Unjudged("it replaced itself while it was measured")


class Unjudged(Exception):
    pass


async def picture(tab, session, path: Path) -> None:
    size = (await session.send("Page.getLayoutMetrics"))["cssContentSize"]
    clip = {"x": 0, "y": 0, **{side: min(PICTURE_SIDE, max(VIEWPORT[side], size[side])) for side in VIEWPORT}}
    await tab.screenshot(path=path, full_page=True, clip=clip, animations="disabled")


async def measured_page(context, site: Site, page: str, target: Path, side: str) -> dict:
    """
    Args:
        context: A fresh browser context.
        site: The site of the page.
        page: Name of the page.
        target: The folder of its results.
        side: before or after, the name of its files.

    Returns:
        Its axe-core violations, its layout and what it could not load. The
        picture shows at most PICTURE_SIDE pixels of each direction.
    """
    await context.route("**/*", site.answer)
    tab = await context.new_page()
    await tab.goto(f"http://{HOST}/{quote(page)}", wait_until="load")
    session = await context.new_cdp_session(tab)
    judge = Judge(session)
    await judge.enter()
    target.mkdir(parents=True, exist_ok=True)
    await picture(tab, session, target / f"{side}.png")
    layout = await judge.run(f"({LAYOUT.read_text(encoding='utf-8')})()")
    await judge.run(f"{axe_source()}\n;0")
    report = await judge.run(AXE_RUN)
    await judge.leave()
    for name, content in (("axe", report), ("layout", layout)):
        (target / f"{side}.{name}.json").write_text(json.dumps(content, indent=2), encoding="utf-8")
    return {"violations": report["violations"], **layout, "refused": sorted(site.refused)}


def axe_source() -> str:
    return Path(os.environ["QUALITY_AXE"]).read_text(encoding="utf-8")


async def judged_side(browser, folder: Path, out: Path, side: str) -> dict:
    """
    Args:
        browser: The running browser.
        folder: The pages of one side.
        out: The result folder.
        side: before or after, the name of its files.

    Returns:
        Per page what measured_page() found, or the reason under `unjudged`
        when it failed or took more than PAGE_SECONDS.
    """
    from playwright.async_api import Error

    found = {}
    for page in pages_of(folder):
        context = await browser.new_context(
            viewport=VIEWPORT, device_scale_factor=PIXEL_RATIO, offline=True, service_workers="block", reduced_motion="reduce", accept_downloads=False
        )
        target = out / "pages" / page.removesuffix(".html")
        try:
            found[page] = await asyncio.wait_for(measured_page(context, Site(folder), page, target, side), PAGE_SECONDS)
        except TimeoutError:
            found[page] = {"unjudged": f"it took more than {PAGE_SECONDS} seconds"}
        except (Error, OSError, Unjudged) as error:
            found[page] = {"unjudged": str(error).partition("\n")[0]}
        await context.close()
    return found


async def axe_version(browser) -> str:
    tab = await browser.new_page()
    await tab.evaluate(axe_source())
    version = await tab.evaluate("() => axe.version")
    await tab.close()
    return version
