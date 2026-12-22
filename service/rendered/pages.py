"""
Args:
    --tree: A checkout or an unpacked archive of this repository.
    --out: Folder to create; it gets the pages of that tree's web app as
        HTML files and the static files they load, as check.py takes them.
    --older: The tree is an earlier version, so a page it does not have yet
        is left out and counts as new.
"""

import argparse
import importlib
import json
import secrets
import shutil
import sys
import tempfile
from pathlib import Path

ROLE_FILES = Path("ansible") / "roles" / "web-app-cst-quality-check" / "files"
SAMPLE = Path(__file__).with_name("report.json")
JOB = "0" * 32
NOT_FOUND = 404
CLIENT = {"X-Real-IP": "203.0.113.7"}
PAGES = {
    "index": ("/", 200),
    "report": (f"/r/{JOB}", 200),
    "privacy": ("/privacy", 200),
    "terms": ("/terms", 200),
    "notices": ("/notices", 200),
    "missing": ("/r/none", NOT_FOUND),
}


def app_of(tree: Path, work: Path):
    """
    Args:
        tree: The tree whose web app is wanted.
        work: Folder for its state, its secret and its configuration.

    Returns:
        The app as the local stack configures it, one finished report
        stored. The captcha is off: its widget is no file of the tree.
    """
    reports = work / "state" / "reports"
    reports.mkdir(parents=True)
    (work / "state" / "spool").mkdir()
    shutil.copy(SAMPLE, reports / f"{JOB}.json")
    (work / "secret").write_text(secrets.token_hex(), encoding="ascii")
    settings = json.loads((tree / "service" / "dev" / "config.json").read_text(encoding="utf-8"))
    settings.update(state_dir=str(work / "state"), legal_dir=str(tree / ROLE_FILES / "legal"), secret_file=str(work / "secret"))
    settings["access"]["captcha"] = False
    (work / "config.json").write_text(json.dumps(settings), encoding="utf-8")
    sys.path[:0] = [str(tree / "service" / "web"), str(tree / ROLE_FILES / "python")]
    sys.modules["launcher"] = importlib.import_module("script")
    return importlib.import_module("quality_web").create_app(str(work / "config.json"))


def write_pages(app, out: Path, older: bool) -> None:
    """
    Args:
        app: The web app.
        out: Folder to create.
        older: Whether a page the app does not have yet is left out.

    Raises:
        SystemExit: A page answers another status than it should.
    """
    shutil.copytree(app.static_folder, out / "static")
    client = app.test_client(use_cookies=False)
    for name, (path, status) in PAGES.items():
        response = client.get(path, headers=CLIENT)
        if older and response.status_code == NOT_FOUND != status:
            print(f"pages: {path} is new", file=sys.stderr)
            continue
        if response.status_code != status:
            raise SystemExit(f"pages: {path} answers {response.status_code} instead of {status}; run the service tests of that tree")
        (out / f"{name}.html").write_bytes(response.get_data())


def main(argv: list) -> None:
    parser = argparse.ArgumentParser(allow_abbrev=False, description="Write the pages of this repository's web app to files.")
    parser.add_argument("--tree", type=Path, required=True, metavar="DIR", help="checkout or unpacked archive to read the web app from")
    parser.add_argument("--out", type=Path, required=True, metavar="DIR", help="folder to create for the pages")
    parser.add_argument("--older", action="store_true", help="leave out a page this earlier version does not have yet")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="quality-pages-") as work:
        write_pages(app_of(args.tree.resolve(), Path(work)), args.out, args.older)


if __name__ == "__main__":
    main(sys.argv[1:])
