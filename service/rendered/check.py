"""
Args:
    --before: Folder of the pages before the change, or left out for new pages.
    --after: Folder of the pages after it, HTML files with what they load,
        served as the root of one site.
    --out: Folder to create; per page it gets the picture, the axe-core
        report and the measured layout of each side, and report.json.

Environment:
    QUALITY_AXE: axe.min.js of axe-core; `nix develop .#rendered` sets it.

Exit codes:
    0 the pages after the change are clean, 1 findings, 2 usage error or the
    network could not be left.
"""

import argparse
import json
import mimetypes
import os
import sys
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

HOST = "page.invalid"
VIEWPORT = {"width": 1280, "height": 800}
PIXEL_RATIO = 2
FULL_SCORE = 100
WEIGHTS = {"critical": 25, "serious": 25, "moderate": 10, "minor": 5}
LAYOUT_SEVERITY = "moderate"
AXE_RUN = "() => axe.run(document, {resultTypes: ['violations']})"
LAYOUT = Path(__file__).with_name("layout.js")
LOOPBACK = "lo"
UNKNOWN_TYPE = "application/octet-stream"


def interfaces() -> set:
    lines = Path("/proc/self/net/dev").read_text(encoding="ascii").splitlines()
    return {line.partition(":")[0].strip() for line in lines if ":" in line}


def leave_network() -> None:
    """
    Raises:
        OSError: The kernel allows this user no network namespace of its own.
    """
    if interfaces() <= {LOOPBACK}:
        return
    os.unshare(os.CLONE_NEWNET if os.geteuid() == 0 else os.CLONE_NEWUSER | os.CLONE_NEWNET)


def pages_of(folder: Path | None) -> list:
    return [] if folder is None else sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*.html"))


class Site:
    def __init__(self, folder: Path):
        """
        Args:
            folder: The folder served as the root of the site.
        """
        self.folder = folder.resolve()
        self.refused = set()

    def file_of(self, url: str) -> Path | None:
        """
        Args:
            url: What the page asks for.

        Returns:
            The file of the folder behind it, or None for another host and
            for a path that is no file inside the folder.
        """
        parts = urlsplit(url)
        path = (self.folder / unquote(parts.path).lstrip("/")).resolve()
        inside = parts.hostname == HOST and path.is_relative_to(self.folder)
        return path if inside and path.is_file() else None

    def answer(self, route) -> None:
        path = self.file_of(route.request.url)
        if path is None:
            self.refused.add(route.request.url)
            route.abort()
            return
        kind, _encoding = mimetypes.guess_type(path.name)
        route.fulfill(body=path.read_bytes(), content_type=UNKNOWN_TYPE if kind is None else kind)


def judged_side(browser, folder: Path, out: Path, side: str) -> dict:
    """
    Args:
        browser: The running browser.
        folder: The pages of one side.
        out: The result folder.
        side: before or after, the name of its files.

    Returns:
        Per page its axe-core violations and its layout. The picture, the
        whole axe-core report and the layout lie under the page's name.
    """
    site = Site(folder)
    context = browser.new_context(
        viewport=VIEWPORT, device_scale_factor=PIXEL_RATIO, offline=True, service_workers="block", reduced_motion="reduce"
    )
    context.route("**/*", site.answer)
    axe, layout = Path(os.environ["QUALITY_AXE"]).read_text(encoding="utf-8"), LAYOUT.read_text(encoding="utf-8")
    found = {}
    for page in pages_of(folder):
        site.refused.clear()
        target = out / page.removesuffix(".html")
        target.mkdir(parents=True, exist_ok=True)
        tab = context.new_page()
        tab.goto(f"http://{HOST}/{quote(page)}", wait_until="load")
        tab.screenshot(path=target / f"{side}.png", full_page=True, animations="disabled")
        measured = tab.evaluate(layout)
        tab.evaluate(axe)
        report = tab.evaluate(AXE_RUN)
        tab.close()
        for name, content in (("axe", report), ("layout", measured)):
            (target / f"{side}.{name}.json").write_text(json.dumps(content, indent=2), encoding="utf-8")
        found[page] = {"violations": report["violations"], **measured, "refused": sorted(site.refused)}
    context.close()
    return found


def findings_of(page: str, seen: dict) -> list:
    """
    Args:
        page: Name of the page.
        seen: Its entry of judged_side().

    Returns:
        One finding per violated axe-core rule, per row of controls with
        uneven heights and per pair of elements that overlap.
    """
    axe = [
        finding(page, f"axe.{item['id']}", item["impact"], [" ".join(map(str, node["target"])) for node in item["nodes"]], item["help"])
        for item in seen["violations"]
    ]
    uneven = [
        finding(page, "layout.uneven-toolbar", LAYOUT_SEVERITY, [bar["target"]], f"Controls in one row differ by {bar['difference']:g} px in height")
        for bar in seen["toolbars"]
        if bar["uneven"]
    ]
    return axe + uneven + [finding(page, "layout.overlap", LAYOUT_SEVERITY, pair, "Two elements lie on each other") for pair in seen["overlaps"]]


def finding(page: str, rule: str, severity: str, targets: list, message: str) -> dict:
    return {"page": page, "rule": rule, "severity": severity, "targets": targets, "message": message}


def ux_of(findings: list) -> int:
    return max(0, FULL_SCORE - sum(WEIGHTS[item["severity"]] for item in findings))


def report_of(before: dict, after: dict, versions: dict) -> dict:
    """
    Args:
        before: judged_side() of the pages before the change.
        after: That of the pages after it.
        versions: Tool name to version.

    Returns:
        The value of the pages as they ship: every finding after the change
        lowers it, `new` marks those the page did not have before.
    """
    known = {(item["page"], item["rule"], *item["targets"]) for page, seen in before.items() for item in findings_of(page, seen)}
    found = [item for page, seen in after.items() for item in findings_of(page, seen)]
    return {
        "ux": ux_of(found),
        "findings": [{**item, "new": (item["page"], item["rule"], *item["targets"]) not in known} for item in found],
        "refused": {page: seen["refused"] for page, seen in after.items() if seen["refused"]},
        "pages": sorted({*before, *after}),
        "versions": versions,
    }


def check(before: Path | None, after: Path, out: Path) -> dict:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        old = {} if before is None else judged_side(browser, before, out, "before")
        new = judged_side(browser, after, out, "after")
        versions = {"chromium": browser.version, "axe-core": axe_version(browser)}
        browser.close()
    report = report_of(old, new, versions)
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def axe_version(browser) -> str:
    tab = browser.new_page()
    tab.evaluate(Path(os.environ["QUALITY_AXE"]).read_text(encoding="utf-8"))
    version = tab.evaluate("() => axe.version")
    tab.close()
    return version


def lines_of(report: dict) -> list:
    lines = [
        f"{item['page']}: {item['rule']} [{item['severity']}] {item['message']}: {', '.join(item['targets'])}{'' if item['new'] else ' (before too)'}"
        for item in report["findings"]
    ]
    lines += [f"{page}: not loaded: {url}" for page, urls in report["refused"].items() for url in urls]
    return [*lines, f"ux: {report['ux']}"]


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False, description="Photograph and measure pages before and after a change, without network.")
    parser.add_argument("--before", type=Path, metavar="DIR", help="pages before the change; leave it out for new pages")
    parser.add_argument("--after", type=Path, required=True, metavar="DIR", help="pages after the change")
    parser.add_argument("--out", type=Path, required=True, metavar="DIR", help="folder to create for pictures and reports")
    args = parser.parse_args(argv)
    if "QUALITY_AXE" not in os.environ:
        parser.error("QUALITY_AXE is not set; run it in `nix develop .#rendered`")
    if not pages_of(args.after):
        parser.error(f"--after {args.after} holds no HTML page; pass the folder of the rendered pages")
    try:
        leave_network()
        args.out.mkdir(parents=True)
    except FileExistsError:
        parser.error(f"--out {args.out} exists; name a new folder")
    except OSError as error:
        parser.error(f"cannot leave the network ({error.strerror}); run it under `sudo unshare --net`")
    report = check(args.before, args.after, args.out)
    print("\n".join(lines_of(report)))
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
