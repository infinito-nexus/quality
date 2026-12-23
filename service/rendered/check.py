"""
Args:
    --before: Folder of the pages before the change, or left out for new pages.
    --after: Folder of the pages after it, HTML files with what they load,
        served as the root of one site.
    --out: Folder to create; it gets report.json and, below pages/, per page
        the picture, the axe-core report and the measured layout of each side.

Environment:
    QUALITY_AXE: axe.min.js of axe-core; `nix develop .#rendered` sets it.

Exit codes:
    0 the pages after the change are clean, 1 findings, 2 usage error, a page
    that could not be judged, a browser that does not start or a network that
    could not be left.
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from judge import axe_version, judged_side, leave_network, pages_of

FULL_SCORE = 100
WEIGHTS = {"critical": 25, "serious": 25, "moderate": 10, "minor": 5}
LAYOUT_SEVERITY = "moderate"
AXE_RULE = "axe."
KEPT_VARIABLES = ("FONTCONFIG_FILE", "FONTCONFIG_PATH", "HOME", "LANG", "PATH", "TMPDIR")


class NoBrowser(Exception):
    pass


def findings_of(page: str, seen: dict) -> list:
    """
    Args:
        page: Name of the page.
        seen: Its entry of judged_side().

    Returns:
        One finding per violated axe-core rule, per row of controls with
        uneven heights and per pair of elements that overlap; none for a
        page that was not judged.
    """
    if "unjudged" in seen:
        return []
    axe = [
        finding(page, f"{AXE_RULE}{item['id']}", item["impact"], [" ".join(map(str, node["target"])) for node in item["nodes"]], item["help"])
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


def is_new(item: dict, earlier: list) -> bool:
    """
    Args:
        item: A finding after the change.
        earlier: Every finding before it.

    Returns:
        True when the page did not have it: for axe-core, whose selectors
        change with every neighbour, when more elements violate the rule.
    """
    alike = [old["targets"] for old in earlier if (old["page"], old["rule"]) == (item["page"], item["rule"])]
    if item["rule"].startswith(AXE_RULE):
        return len(item["targets"]) > sum(map(len, alike))
    return item["targets"] not in alike


def all_findings(side: dict) -> list:
    return [item for page, seen in side.items() for item in findings_of(page, seen)]


def told(side: dict, key: str) -> dict:
    return {page: seen[key] for page, seen in side.items() if seen.get(key)}


def report_of(before: dict, after: dict, versions: dict) -> dict:
    """
    Args:
        before: judged_side() of the pages before the change.
        after: That of the pages after it.
        versions: Tool name to version.

    Returns:
        The value of the pages as they ship: every finding after the change
        lowers it, `new` marks those the page did not have before. It is
        None while a page after the change was not judged.
    """
    earlier, found = all_findings(before), all_findings(after)
    unjudged = {"before": told(before, "unjudged"), "after": told(after, "unjudged")}
    return {
        "ux": None if unjudged["after"] else ux_of(found),
        "findings": [{**item, "new": is_new(item, earlier)} for item in found],
        "refused": told(after, "refused"),
        "unjudged": unjudged,
        "pages": sorted({*before, *after}),
        "versions": versions,
    }


async def check(before: Path | None, after: Path, out: Path) -> dict:
    """
    Args:
        before: Folder of the pages before the change, or None.
        after: Folder of the pages after it.
        out: The result folder, still empty.

    Returns:
        report_of() both sides, also written to the result folder.

    Raises:
        NoBrowser: The browser does not start; nothing was written.
    """
    from playwright.async_api import Error, async_playwright

    kept = {name: os.environ[name] for name in KEPT_VARIABLES if name in os.environ}
    async with async_playwright() as playwright:
        try:
            browser = await playwright.chromium.launch(chromium_sandbox=True, env=kept)
        except Error as error:
            raise NoBrowser(str(error).partition("\n")[0]) from error
        old = {} if before is None else await judged_side(browser, before, out, "before")
        new = await judged_side(browser, after, out, "after")
        versions = {"chromium": browser.version, "axe-core": await axe_version(browser)}
        await browser.close()
    report = report_of(old, new, versions)
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def printable(text: str) -> str:
    return "".join(char if char.isprintable() else ascii(char)[1:-1] for char in text)


def lines_of(report: dict) -> list:
    lines = [
        f"{item['page']}: {item['rule']} [{item['severity']}] {item['message']}: {', '.join(item['targets'])}{'' if item['new'] else ' (before too)'}"
        for item in report["findings"]
    ]
    lines += [f"{page}: not loaded: {url}" for page, urls in report["refused"].items() for url in urls]
    lines += [f"{page}: not judged ({side}): {reason}" for side, pages in report["unjudged"].items() for page, reason in pages.items()]
    return [printable(line) for line in [*lines, f"ux: {'–' if report['ux'] is None else report['ux']}"]]


def exit_code(report: dict) -> int:
    if any(report["unjudged"].values()):
        return 2
    return 1 if report["findings"] else 0


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False, description="Photograph and measure pages before and after a change, without network.")
    parser.add_argument("--before", type=Path, metavar="DIR", help="pages before the change; leave it out for new pages")
    parser.add_argument("--after", type=Path, required=True, metavar="DIR", help="pages after the change")
    parser.add_argument("--out", type=Path, required=True, metavar="DIR", help="folder to create for pictures and reports")
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        parser.error("as root the browser runs without its sandbox; run it as a normal user")
    if "QUALITY_AXE" not in os.environ:
        parser.error("QUALITY_AXE is not set; run it in `nix develop .#rendered`")
    for name, folder in (("--before", args.before), ("--after", args.after)):
        if folder is not None and not pages_of(folder):
            parser.error(f"{name} {folder} holds no HTML page; pass the folder of the rendered pages")
    try:
        leave_network()
    except OSError as error:
        parser.error(f"cannot leave the network ({error.strerror}); run it on a machine that allows unprivileged user namespaces, the sandbox of the browser needs them too")
    try:
        args.out.mkdir(parents=True)
    except OSError as error:
        parser.error(f"cannot create --out {args.out} ({error.strerror}); name a new folder")
    try:
        report = asyncio.run(check(args.before, args.after, args.out))
    except NoBrowser as error:
        args.out.rmdir()
        parser.error(f"the browser does not start ({error}); run it in `nix develop .#rendered`")
    print("\n".join(lines_of(report)))
    return exit_code(report)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
