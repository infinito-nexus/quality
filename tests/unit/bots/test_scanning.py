import pytest

from quality import QualityError
from quality.scanning import EMPTY, parse


def test_absent_or_empty_file_opts_out_of_nothing():
    assert parse(None) == EMPTY
    assert parse(b"") == EMPTY
    assert EMPTY.disabled("coderabbit") is None


def test_disabled_tool_carries_its_reason_and_enabled_tool_opts_in():
    scanning = parse(
        b"tools:\n"
        b"  coderabbit: {enabled: false, reason: code must not leave for third parties}\n"
        b"  greptile: {enabled: true, reason: accepted into the open-source programme}\n"
        b"paths:\n"
        b"  exclude: [vendor/]\n"
    )
    assert scanning.disabled("coderabbit") == "code must not leave for third parties"
    assert scanning.disabled("greptile") is None
    assert scanning.tool("greptile").enabled is True
    assert scanning.excludes("vendor/lib.py") is True
    assert scanning.excludes("src/lib.py") is False


def test_docstring_style_is_read_trimmed_and_absent_means_none():
    assert parse(b"docstring_style: ' args-returns '\n").docstring_style == "args-returns"
    assert parse(b"paths: {exclude: [vendor/]}\n").docstring_style is None
    assert EMPTY.docstring_style is None


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"docstring_style: ''\n", "docstring_style must be a non-empty style name"),
        (b"docstring_style: [google]\n", "docstring_style must be a non-empty style name"),
        (b"tools:\n  coderabbit: {enabled: false}\n", "missing key 'reason'"),
        (b"tools:\n  coderabbit: {enabled: false, reason: '  '}\n", "missing key 'reason'"),
        (b"tools:\n  coderabbit: {reason: why}\n", "missing key 'enabled'"),
        (b"tools:\n  coderabbit: {enabled: no-thanks, reason: why}\n", "missing key 'enabled'"),
        (b"tools:\n  coderabbit: {enabled: false, reason: why, until: soon}\n", "unknown key 'until'"),
        (b"tool:\n  coderabbit: {enabled: false, reason: why}\n", "unknown key 'tool'"),
        (b"paths:\n  exclude: vendor/\n", "paths.exclude must be a list"),
        (b"- coderabbit\n", "must be a mapping"),
        (b"tools: [\n", "not valid YAML"),
    ],
)
def test_malformed_entry_is_refused(data: bytes, message: str):
    with pytest.raises(QualityError, match=message):
        parse(data)


@pytest.mark.parametrize(
    "data",
    [
        b"tools:\n  greptile: {enabled: true, reason: opted in}\ntools:\n  coderabbit: {enabled: false, reason: why}\n",
        b"tools:\n  coderabbit: {enabled: false, reason: why}\n  coderabbit: {enabled: true, reason: why}\n",
        b"tools:\n  coderabbit: {enabled: false, reason: why, reason: other}\n",
        b"tools:\n  coderabbit:\n    <<: {enabled: true, enabled: false, reason: why}\n",
        b"tools:\n  coderabbit:\n    <<: [{reason: why}, {enabled: true, enabled: false}]\n",
    ],
)
def test_repeated_key_at_any_level_is_refused(data: bytes):
    with pytest.raises(QualityError, match="not valid YAML"):
        parse(data)


def test_a_merged_key_may_still_be_overridden():
    data = b"tools:\n  greptile: &base {enabled: true, reason: inherited}\n  coderabbit:\n    <<: *base\n    enabled: false\n"
    explicit = b"tools:\n  greptile: {enabled: true, reason: inherited}\n  coderabbit: {enabled: false, reason: inherited}\n"
    assert parse(data) == parse(explicit)


def test_a_merged_mapping_that_overrides_its_own_merge_is_no_duplicate():
    data = (
        b"tools:\n"
        b"  greptile: &base\n"
        b"    <<: {enabled: true, reason: inherited}\n"
        b"    enabled: false\n"
        b"  coderabbit:\n"
        b"    <<: *base\n"
    )
    explicit = b"tools:\n  greptile: {enabled: false, reason: inherited}\n  coderabbit: {enabled: false, reason: inherited}\n"
    assert parse(data) == parse(explicit)
