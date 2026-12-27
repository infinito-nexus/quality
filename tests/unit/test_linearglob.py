import itertools
import time
from pathlib import Path

import pathspec
import pytest

from quality import QualityError
from quality.declared.ports import PATH, port_sources
from quality.ignorefile import parse
from quality.linearglob import glob_spec
from quality.ruledata import BUILTIN, load, locate
from tests.unit.deep.support import binding, snapshot_of

DATA = load(locate(str(Path(__file__).resolve().parents[2] / "rules")))
LIMITS = binding("clean.duplicate-port", BUILTIN).settings["declared_globs"]
BUDGET = 2.0

PATTERNS = [
    "*.env*",
    "meta/services.yml",
    "roles/*/vars/*.yml",
    "**/*.js",
    "web/*.js",
    "web/",
    "/a.py",
    "a.py",
    "!a.js",
    "a/**/b",
    "a/**",
    "**/b/c",
    "x*y",
    "?.txt",
    "[ab].c",
    "[!ab].c",
    "*.md",
    "/docs/*.md",
    "a/b/",
    "**",
    "a/**/**/b",
    "\\#x",
    "dir/*",
    "*/x",
    "f*o*o",
]
PATHS = [
    "a.py",
    "x/a.py",
    "a.js",
    "web/a.js",
    "web/x/a.js",
    "meta/services.yml",
    "roles/r/vars/m.yml",
    "roles/r/vars/x/m.yml",
    "a.env.local",
    "docs/x.md",
    "x/docs/y.md",
    "a/b",
    "a/x/b",
    "a/x/y/b",
    "a/b/c",
    "q/b/c",
    "xzzy",
    "ab.txt",
    "a.c",
    "c.c",
    "#x",
    "dir/f/g",
    "fxoyo",
]


@pytest.mark.parametrize("combo", list(itertools.combinations(PATTERNS, 2)))
def test_the_linear_matcher_agrees_with_pathspec(combo):
    reference = pathspec.GitIgnoreSpec.from_lines(list(combo))
    spec = glob_spec(list(combo))
    assert [spec.match_file(path) for path in PATHS] == [reference.match_file(path) for path in PATHS]


@pytest.mark.parametrize("blank", ["", " ", "/", "!", "!/", "# a.py"])
def test_a_pattern_without_a_name_matches_nothing_and_leaves_the_others(blank):
    spec = glob_spec([blank, "a.py", blank])
    assert spec.match_file("a.py")
    assert not spec.match_file("b.py")


def test_many_recursive_segments_match_a_long_path_without_backtracking():
    spec = glob_spec(["**/" + "a/**/" * 7 + "b"])
    path = "/".join(["a"] * 40) + "/c"
    start = time.perf_counter()
    assert not spec.match_file(path)
    assert time.perf_counter() - start < BUDGET


def test_long_wildcard_segments_match_without_backtracking():
    spec = glob_spec(["**/*a*a*/**/*a*b"])
    path = "a" * 400 + "/" + "a" * 400 + "/c"
    start = time.perf_counter()
    assert not spec.match_file(path)
    assert time.perf_counter() - start < BUDGET


def test_a_waiver_glob_with_many_recursive_segments_covers_a_long_path_fast():
    rule = "coding.unused-import"
    glob = "**/" + "a/**/" * 7 + "b"
    entry = parse(f"- rule: {rule}\n  paths: ['{glob}']\n  reason: why\n".encode(), DATA)[0]
    path = "/".join(["a"] * 40) + "/c"
    start = time.perf_counter()
    assert not entry.covers(rule, path)
    assert entry.covers(rule, path + "/b")
    assert time.perf_counter() - start < BUDGET


def test_more_port_globs_than_the_count_bound_stop_the_check(tmp_path):
    globs = "".join(f"  - 'f{number}.yml'\n" for number in range(LIMITS["count"] + 1))
    with pytest.raises(QualityError, match="globs, more than"):
        port_sources(snapshot_of(tmp_path, {PATH: f"sources:\n{globs}"}), LIMITS)
