import pytest

from quality.generic.source.jinja.statements import broken_template

WHOLE = [
    "",
    "plain { text } # %",
    "{{ a }}\n{{ 'b' ~ c.d[0] | default('x', true) | join(', ') }}\n",
    "{{ {'a': [1, 2.5, 0x1f], 'b': {}} | to_json }}{{ (1, 2)[0] }}{{ () }}",
    "{{ a if b else c }}{{ a if b }}{{ not a is defined and b not in [c] }}",
    "{{ a is divisibleby 3 }}{{ a is not none or b is sameas(c) }}",
    "{{ f(1, *args, key=2, **more) }}{{ a[1:2, ::3] }}{{ a[:] }}{{ -a ** 2 // 3 }}",
    "{{ 'a' 'b' }}{{ '}}' }}{{ \"%}\" }}{{ {'a': {'b': 1}}}}",
    "{# {{ a | }} #}{%- raw -%} {{ a | }} {%- endraw +%}\n",
    "{% for a, b in c.items() if a recursive %}{{ loop(b) }}{% else %}-{% endfor %}",
    "{% if a %}{% elif b, %}{% else %}{% endif %}{% if a: %}{% endif %}",
    "{% set a = 1, 2 %}{% set ns.b = 3 %}{% set c | upper %}x{% endset %}",
    "{% with a = 1, b = a %}{% endwith %}{% with %}{% endwith %}{% autoescape true %}{% endautoescape %}",
    "{% block a scoped required %}\n{# x #}{% endblock a %}{% extends 'b' %}",
    "{% include ['a', 'b'] ignore missing without context %}{% import 'a' as b with context %}",
    "{% from 'a' import b as c, d with context %}{% from 'a' import b %}",
    "{% macro m(a, b=1) %}{{ caller() }}{% endmacro %}{% call(x) m(1) %}{% endcall %}",
    "{% filter upper | indent(2) %}{% endfilter %}{% print a, b %}{% do a.append(1) %}",
    "{% for a in b %}{% break %}{% continue %}{% endfor %}{% debug %}",
    "{% trans count=n %}one{% pluralize count %}many{% endtrans %}",
]
BROKEN = [
    ("\n{{ a | }}", 2),
    ("{{ a }}\n\n{{ a b }}\n", 3),
    ("{{ }}", 1),
    ("{{ (a ]}}", 1),
    ("{{ a) }}", 1),
    ("{{ a ? b }}", 1),
    ("{{ 'a }}\n", 1),
    ("{{ '\\x' }}", 1),
    ("{{ a\u00b0b }}", 1),
    ("{{ a\n\n", 1),
    ("a\n{# b", 2),
    ("a\n{% raw %}\n{{ b }}", 2),
    ("{% if a %}\nb\n{{ c }}", 3),
    ("{% if a %}\n{% endfor %}\n", 2),
    ("{% endif %}", 1),
    ("{% fro a in b %}{% endfor %}", 1),
    ("{% 1 %}", 1),
    ("{% for a.b in c %}{% endfor %}", 1),
    ("{% for a of b %}{% endfor %}", 1),
    ("{% if a = b %}{% endif %}", 1),
    ("{% set none = 1 %}", 1),
    ("{% set 'a' = 1 %}", 1),
    ("{% call a %}{% endcall %}", 1),
    ("{% macro m(a=1, b) %}{% endmacro %}", 1),
    ("{% macro m(a,) %}{% endmacro %}", 1),
    ("{% from 'a' import _b %}", 1),
    ("{% from 'a' import b, %}", 1),
    ("{% block a required %}text{% endblock %}", 1),
    ("{{ f(a=1, 2) }}", 1),
    ("{{ f(**a, *b) }}", 1),
    ("{{ [1 2] }}", 1),
    ("{{ {'a' 1} }}", 1),
    ("{{ a. }}", 1),
    ("{{ a is defined is true }}", 1),
]


@pytest.mark.parametrize("text", WHOLE)
def test_whole_template(text):
    assert broken_template(text) == []


@pytest.mark.parametrize(("text", "line"), BROKEN)
def test_broken_template(text, line):
    assert broken_template(text) == [line]
    assert broken_template(text.replace("\n", "\r\n")) == [line]


def test_unknown_tag_is_not_judged():
    assert broken_template("{% cache 'a' %}{% endcache %}{{ a | }}") == []
    assert broken_template("{% switch a %}{% endswitch %}{{ a | }}") == []


def test_own_delimiters_are_not_judged():
    header = "#jinja2: variable_start_string: '[%', variable_end_string: '%]'"
    assert broken_template(f"{header}\n{{{{ a | }}}}") == []
    assert broken_template("#jinja2: lstrip_blocks: True\n{{ a | }}") == [2]


@pytest.mark.parametrize("piece", ["(", "{{", "not ", "-", "{% if a %}", "[a, ", "'", "{%", "{% raw %}", "1_"])
def test_deep_nesting_does_not_raise(piece):
    assert broken_template("{{ " + piece * 50_000) in ([], [1])
