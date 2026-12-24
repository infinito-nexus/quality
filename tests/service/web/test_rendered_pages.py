import shutil
import subprocess
import sys

import pytest

from tests.service.support import ROOT, load_module

PAGES = ROOT / "service" / "rendered" / "pages.py"
pages = load_module("rendered_pages", PAGES)


class Answers:
    def __init__(self, folder, status: int):
        self.static_folder = str(folder)
        self.status_code = status

    def test_client(self, **_options):
        return self

    def get(self, _path, **_options):
        return self

    def get_data(self) -> bytes:
        return b""


def test_every_page_of_the_web_app_is_written_with_the_files_it_loads(tmp_path):
    out = tmp_path / "out"
    done = subprocess.run([sys.executable, "-B", str(PAGES), "--tree", str(ROOT), "--out", str(out)], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    written = {path.stem: path.read_bytes() for path in out.glob("*.html")}
    assert set(written) == set(pages.PAGES)
    assert len(set(written.values())) == len(written)
    assert (out / "static" / "style.css").read_bytes() == (ROOT / "service" / "web" / "quality_web" / "static" / "style.css").read_bytes()


def test_a_page_that_answers_another_status_stops_the_run(tmp_path):
    (tmp_path / "static").mkdir()
    with pytest.raises(SystemExit) as caught:
        pages.write_pages(Answers(tmp_path / "static", 500), tmp_path / "out", True)
    assert caught.value.code != 0
    assert not list((tmp_path / "out").glob("*.html"))


def test_only_an_older_tree_may_lack_a_page(tmp_path):
    (tmp_path / "static").mkdir()
    app = Answers(tmp_path / "static", 404)
    pages.write_pages(app, tmp_path / "older", True)
    assert [path.name for path in (tmp_path / "older").glob("*.html")] == ["missing.html"]
    with pytest.raises(SystemExit):
        pages.write_pages(app, tmp_path / "now", False)


@pytest.mark.needs("make")
def test_the_older_state_is_unpacked_with_its_own_texts(tmp_path):
    def run(*argv):
        return subprocess.run(argv, cwd=repository, capture_output=True, text=True, check=True).stdout.strip()

    repository, out = tmp_path / "repository", tmp_path / "out"
    source = repository / "locale" / "quality.yml"
    source.parent.mkdir(parents=True)
    (repository / "service").mkdir()
    for name in ("Makefile", "service/web.env"):
        shutil.copyfile(ROOT / name, repository / name)
    run("git", "init", "--quiet")
    commits = []
    for text in ("old", "new"):
        source.write_text(text, encoding="utf-8")
        run("git", "add", ".")
        run("git", "-c", "user.name=test", "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", "commit", "--quiet", "--message", text)
        commits.append(run("git", "rev-parse", "HEAD"))
    run("make", "rendered-base", f"RENDERED={out}", f"RENDERED_BASE={commits[0]}")
    assert (out / "base" / "locale" / "quality.yml").read_text(encoding="utf-8") == "old"
