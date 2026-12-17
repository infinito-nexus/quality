import time
from pathlib import Path

import pytest

from quality.kinds import interpreter_name, mask_jinja
from quality.ruledata import load

KINDS = load(Path(__file__).resolve().parents[2] / "rules").kinds
BASH = b"#!/bin/bash\n"
TEMPLATE = "{# base #}\nFROM {{ image }}\n{% if dev %}RUN true{% endif %}\nFROM {{\n  tag }}\n"
MEBIBYTE = 1 << 20
BOUND_SECONDS = 10
DIGITS = "0" * 40000
DIGITS_SECONDS = 0.5


@pytest.mark.parametrize(
    ("path", "first_line", "expected"),
    [
        ("deploy", BASH, {"shell"}),
        ("deploy", b"#!/usr/bin/env -S python3 -u\n", {"python"}),
        ("deploy", b"echo hi\n", set()),
        ("run.sh", b"#!/usr/bin/env python3\n", {"shell"}),
        ("deploy.sh.j2", b"", {"jinja", "shell"}),
        ("deploy.sh.J2", b"", {"jinja", "shell"}),
        ("site.yml.Jinja2", b"", {"jinja", "yaml"}),
        ("run.JINJA", BASH, {"jinja", "shell"}),
        ("compose.yml.j2", b"", {"jinja", "yaml"}),
        ("run.j2", BASH, {"jinja", "shell"}),
        ("a.j2.j2", BASH, {"jinja", "shell"}),
        ("Dockerfile", b"FROM scratch\n", {"dockerfile"}),
        ("Dockerfile.j2", b"", {"dockerfile", "jinja"}),
        ("Dockerfile.ci", b"", {"dockerfile"}),
        ("Containerfile.base", b"", {"dockerfile"}),
        ("Containerfile.base.j2", b"", {"dockerfile", "jinja"}),
        ("nginx.conf", b"", {"conf", "nginx"}),
        (".env", b"", {"env"}),
        (".github/workflows/ci.yml", b"", {"workflow", "yaml"}),
        ("views/page.HTML.twig", b"", {"markup-template"}),
        ("views/mail.txt.twig", b"", set()),
        ("icons/logo.svg.j2", b"", {"jinja", "svg"}),
    ],
)
def test_kinds_of(path, first_line, expected):
    assert KINDS.kinds_of(path, first_line) == frozenset(expected)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("deploy.sh.j2", {"jinja"}),
        ("deploy.sh.J2", {"jinja"}),
        ("Dockerfile.j2", {"jinja"}),
        ("run.sh", {"shell"}),
    ],
)
def test_parsing_tools_see_no_inner_type(path, expected):
    assert KINDS.parsed_kinds(path, KINDS.kinds_of(path, BASH)) == frozenset(expected)


@pytest.mark.parametrize(
    ("path", "needs"),
    [("deploy", True), ("run.j2", True), ("run.sh.j2", False), ("run.sh", False)],
)
def test_first_line_read_only_without_inner_extension(path, needs):
    assert KINDS.needs_first_line(path) is needs


@pytest.mark.parametrize(
    ("path", "code"),
    [("big.py", True), ("tool", True), ("deploy.sh.j2", True), ("site.yml.j2", False), ("data.json", False)],
)
def test_code_name_follows_the_inner_type(path, code):
    assert KINDS.code_name(path) is code


def test_mask_jinja_blanks_every_tag_and_keeps_offsets():
    masked = mask_jinja(TEMPLATE)
    assert masked == f"{' ' * 10}\nFROM {' ' * 11}\n{' ' * 12}RUN true{' ' * 11}\nFROM   \n{' ' * 8}\n"
    assert len(masked) == len(TEMPLATE)
    assert masked.count("\n") == TEMPLATE.count("\n")


def test_mask_jinja_reads_closing_delimiters_inside_strings_as_text():
    tags = ['{% set x = "%}" %}', "{{ '}}' }}", '{{ "a\\"}}" }}']
    rests = ["FROM a\n", "b\n", "c\n"]
    masked = mask_jinja("".join(tag + rest for tag, rest in zip(tags, rests, strict=True)))
    assert masked == "".join(" " * len(tag) + rest for tag, rest in zip(tags, rests, strict=True))


def test_mask_jinja_leaves_plain_text_and_unclosed_tags():
    text = "FROM python:3.12-slim\nRUN echo ${HOME} {{ open\n"
    assert mask_jinja(text) == text


@pytest.mark.parametrize(
    "text",
    ["{" * MEBIBYTE, '{%"' * (MEBIBYTE // 3), '{{\\"' * (MEBIBYTE // 4), "{#" * (MEBIBYTE // 2)],
    ids=["braces", "statement-strings", "escaped-quotes", "comments"],
)
def test_mask_jinja_takes_linear_time_on_unclosed_tags(text):
    started = time.perf_counter()
    assert mask_jinja(text) == text
    assert time.perf_counter() - started < BOUND_SECONDS


@pytest.mark.parametrize(
    ("word", "name"),
    [("/usr/bin/python3.12", "python"), ("-Sbash", "bash"), ("node", "node"), ("1.2", ""), (DIGITS + "x", DIGITS + "x")],
    ids=["versioned", "env-split", "plain", "version-only", "long-digits"],
)
def test_interpreter_name_drops_a_version_suffix_in_time_linear_in_the_word(word, name):
    started = time.process_time()
    assert interpreter_name(word) == name
    assert time.process_time() - started < DIGITS_SECONDS


@pytest.mark.parametrize(
    ("path", "masked"),
    [("Dockerfile.j2", True), ("Containerfile.base.jinja2", True), ("Dockerfile.ci", False), ("Dockerfile", False)],
)
def test_parser_text_masks_only_jinja_templates(path, masked):
    assert KINDS.parser_text(path, TEMPLATE) == (mask_jinja(TEMPLATE) if masked else TEMPLATE)
