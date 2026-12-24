import pytest

from quality.adapters.pinproofs import STEPS
from quality.adapters.valuepinning import Pins
from tests.unit.support import def_lines, flagged_by

PATH = "tests/test_tasks.py"
APP = "import yaml\n\nPORT = 80\nDEFAULTS = {'a': 1}\n\n\ndef port(name):\n    return PORT\n\n\ndef render(path, key):\n    return yaml.safe_load(path.read_text())[key]\n"
HEAD = (
    "import json\nimport re\nfrom pathlib import Path\n\nimport pytest\nimport yaml\nfrom ansible.template import Templar\nfrom jinja2 import Environment, FileSystemLoader, Template\n\n"
    "import app\nfrom app import DEFAULTS\n\nROOT = Path(__file__).resolve().parents[1]\nVALUES = yaml.safe_load((ROOT / 'vars.yml').read_text())\n"
    "TEXT = VALUES['text']\nMIXED = {**VALUES, 'debug': True}\n\n\n"
)
SUPPORT = (
    "from pathlib import Path\n\nfrom jinja2 import Template\n\nTEXT = (Path(__file__).resolve().parents[1] / 'a.j2').read_text()\nKEPT = {'kept': '1'}\n\n\n"
    "def show():\n    return Template(TEXT).render(KEPT)\n"
)
RENDER = "def render(name, **values):\n    return Templar(variables=values).template(VALUES[name])\n\n\n"
FILL = "def fill(kept=VALUES['kept']):\n    return Templar(variables={'kept': kept}).template(TEXT)\n\n\n"

METHODS = (
    "class TestA:\n    @classmethod\n    def setup_class(cls):\n        cls.values = yaml.safe_load((ROOT / 'vars.yml').read_text())\n\n"
    "    def show(self, name, **values):\n        return Template(self.values[name]).render(**values)\n\n"
    "    def both(self, **values):\n        return self.show('text', **values), self.show('text', **values)\n\n"
    "    def test_a(self):\n        "
)


def body(*lines, before: str) -> str:
    return f"{before}def test_a():\n" + "".join(f"    {line}\n" for line in lines)


def rendering(value: str, *lines) -> str:
    return body(*lines, f"assert Template(TEXT).render({value}) == 'a = 1'", before="")


def picking(part: str) -> str:
    return body("text = Template(TEXT).render(kept='1')", f"assert {part}", before="")


OWN = {
    "a keyword": rendering("kept='1'"),
    "a mapping": rendering("{'kept': '1'}"),
    "a mapping with a value of the repository beside it": rendering("values", "values = {**VALUES, 'kept': '1'}"),
    "a mapping spread over the keywords": rendering("**values", "values = {**VALUES, 'kept': '1'}"),
    "a mapping below a keyword": rendering("app={'kept': '1'}"),
    "a list": rendering("names=['web']"),
    "a tuple with a value of the repository": rendering("names=(VALUES['kept'], 'web')"),
    "a negative number": rendering("kept=-1"),
    "another render": rendering("kept=first", "first = Template(TEXT).render(kept='1')"),
    "the variables of a templar": body("templar = Templar(loader=None, variables={'kept': '1'})", "assert templar.template(TEXT) == 'a = 1'", before=""),
    "a keyword of a helper": body("mode = 'x'", "assert render('port', mode=mode) == '80'", before=RENDER),
    "a position of a helper": body("assert fill('1') == 'a = 1'", before=FILL),
    "what a helper builds": body(
        "assert Template(TEXT).render(values('1')) == 'a = 1'", before="def values(kept):\n    return {**VALUES, 'kept': kept}\n\n\n"
    ),
    "a constant of the module": body("assert Template(TEXT).render(mode=MODE) == 'a = 1'", before="MODE = 'x'\n\n\n"),
    "a keyword of a method": METHODS + "assert self.show('text', kept='1') == 'a = 1'\n",
    "a mapping beside a keyword of the repository": rendering("{'kept': '1'}, port=VALUES['port']"),
    "a mapping the test only reads before": rendering("values", "values = {'kept': '1'}", "assert len(values) == 1", "assert {**values, 'a': 1} != values"),
    "a template of an environment": body("assert Environment(autoescape=True).from_string(TEXT).render(kept='1') == 'a = 1'", before=""),
    "a template of an environment by its name": body(
        "assert Environment(loader=FileSystemLoader(ROOT / 'templates')).get_template(VALUES['page']).render(kept='1') == 'a = 1'", before=""
    ),
    "a template of an environment with options": body(
        "ENV.filters['up'] = str.upper", "assert ENV.from_string(TEXT).render(kept='1') == 'a = 1'", before="ENV = Environment()\nENV.globals['a'] = 1\n\n\n"
    ),
    "a pair of renders a method returns": METHODS + "assert self.both(kept='1') == ('a = 1', 'a = 1')\n",
}
FOREIGN = {
    "none": rendering(""),
    "an option that stays unset": rendering("kept=None"),
    "a value of the repository": rendering("kept=VALUES['kept']"),
    "a value taken out of a mixed mapping": rendering("kept=MIXED['kept']"),
    "a value got out of a mixed mapping": rendering("kept=MIXED.get(key)", "key = 'kept'"),
    "a value a loop takes out of a mixed mapping": rendering("kept=kept", "for value in MIXED.values():", "    kept = value"),
    "a value a helper takes out of a mixed mapping": body(
        "assert Template(TEXT).render(kept=item(MIXED)) == 'a = 1'", before="def item(values):\n    return values['kept']\n\n\n"
    ),
    "a value a function inside the test takes out of a mixed mapping": rendering("kept=item(MIXED)", "def item(values):", "    return values['kept']"),
    "a value under a key of the test": rendering("values", "values = {}", "values['kept'] = VALUES['kept']"),
    "a value under a key the test names": rendering("{key: VALUES['kept']}", "key = 'kept'"),
    "a value put in by setdefault": rendering("values", "key, values = 'kept', {}", "values.setdefault(key, VALUES['kept'])"),
    "a pair with a value of the repository": rendering("dict([('kept', VALUES['kept'])])"),
    "a value cut by a text of the test": rendering("kept=VALUES['kept'].strip(cut)", "cut = '/'"),
    "a name that also held a text of the test": rendering("kept=kept", "kept = '1'", "kept = VALUES['kept']"),
    "a mapping one branch takes from the repository": rendering("values", "if VALUES:", "    values = VALUES", "else:", "    values = {'a': '1'}"),
    "a mapping chosen by a text of the test": rendering("VALUES if flag else {}", "flag = 'x'"),
    "a mapping under a condition of the test": rendering("values", "flag, values = 'x', {}", "if flag:", "    values = VALUES"),
    "a constant of the code under test": rendering("port=app.PORT"),
    "a mapping of the code under test": rendering("DEFAULTS"),
    "what the code under test returns": rendering("port=app.port('web')"),
    "what the code under test returns for each entry": rendering("ports={name: app.port(name) for name in ('web', 'db')}"),
    "a value taken out of a mapping that adds to one of the code under test": rendering("port=values['port']", "values = {**DEFAULTS, 'debug': True}"),
    "an attribute of an object of the code under test": rendering("port=config.port", "config = app.Config()", "config.debug = True"),
    "a helper that returns a text of the test or a value": body(
        "assert Template(TEXT).render(kept=value('kept')) == 'a = 1'", before="def value(name):\n    if name not in VALUES:\n        return ''\n    return VALUES[name]\n\n\n"
    ),
    "a text a loop adds values to": rendering("kept=text", "text = ''", "for line in VALUES['lines']:", "    text += line"),
    "a name a loop binds again": rendering("kept=kept", "kept = ''", "for kept in VALUES['all']:", "    pass"),
    "a mapping that lost the value of the test": rendering("values", "values = {**VALUES, 'debug': '1'}", "del values['debug']"),
    "a mapping the value of the test was popped from": rendering("values", "values = {**VALUES, 'debug': '1'}", "values.pop('debug')"),
    "an option set on the templar": body(
        "templar = Templar(variables=VALUES)", "templar.strict = True", "assert templar.template(TEXT) == 'a = 1'", before=""
    ),
    "one value a helper takes out of its keywords": body(
        "assert pick(kept=VALUES['kept'], mode='x') == 'a = 1'", before="def pick(**values):\n    return Template(TEXT).render(kept=values['kept'])\n\n\n"
    ),
    "a parameter of the code under test": "@pytest.mark.parametrize(('name', 'port'), [('web', app.PORT)])\ndef test_a(name, port):\n    assert Template(TEXT).render(port=port) == 'a = 1'\n",
    "an option of the templar": body("assert Templar(variables=VALUES, strict=True).template(TEXT) == 'a = 1'", before=""),
    "an option of the call": body("assert Templar(variables=VALUES).template(TEXT, strict=False) == 'a = 1'", before=""),
    "no keyword of a helper": body("assert render('port') == '80'", before=RENDER),
    "the default of a helper": body("assert fill() == 'a = 1'", before=FILL),
    "values of the repository spread over a helper": body("assert fill(**VALUES) == 'a = 1'", before=FILL),
    "a value of the repository handed to a function inside the test": body(
        "def fill(kept):", "    return Templar(variables={'kept': kept}).template(TEXT)", "assert fill(VALUES['kept']) == 'a = 1'", before=""
    ),
    "a value of the test handed to a function inside the test": body(
        "def fill(kept):", "    return Templar(variables={'kept': kept}).template(TEXT)", "assert fill('1') == 'a = 1'", before=""
    ),
    "a mapping a second rendering gets": body(
        "assert Template(TEXT).render(KEPT) == 'a = 1'", "assert Template(VALUES['kept']).render(KEPT) == '1'", before="KEPT = {'kept': '1'}\n\n\n"
    ),
    "no keyword of a method": METHODS + "assert self.show('text') == 'a = 1'\n",
    "what a fixture gives": "@pytest.fixture\ndef values():\n    return {'mode': 'x'}\n\n\ndef test_a(values):\n    assert Template(TEXT).render(values) == 'a = 1'\n",
    "an attribute": rendering("self.values"),
    "a mapping a later one may overwrite": rendering("{'kept': '1', **VALUES}"),
    "a mapping filled by a helper": body("values = {'kept': '1'}", "fill(values)", "assert Template(TEXT).render(values) == 'a = 1'", before="def fill(values):\n    values.update(VALUES)\n\n\n"),
    "a mapping under a second name": rendering("values", "values = {'kept': '1'}", "other = values", "other.update(VALUES)"),
    "a list a function inside the test fills": rendering("names=names", "names = []", "def visit(node):", "    names.append(node)", "visit(VALUES)"),
    "a list the module fills": body("assert Template(TEXT).render(names=NAMES) == 'a = 1'", before="NAMES = []\nfor name in VALUES:\n    NAMES.append(name)\n\n\n"),
    "a name a method binds for the module": body("assert Template(TEXT).render(kept=KEPT) == 'a = 1'", before="KEPT = '1'\n\n\ndef setup_module():\n    global KEPT\n    KEPT = VALUES['kept']\n\n\n"),
    "a keyword a helper takes out": body("assert show(mode='x', kept=VALUES['kept']) == 'a = 1'", before="def show(**values):\n    mode = values.pop('mode')\n    return Template(VALUES[mode]).render(values)\n\n\n"),
    "a keyword that fills another parameter": body(
        "case = {'name': 'text', 'kept': VALUES['kept']}", "assert show(**case) == 'a = 1'", before="def show(name, **values):\n    return Template(VALUES[name]).render(values)\n\n\n"
    ),
    "a helper with two returns": body(
        "assert show(kept='1') == 'a = 1'", before="def show(kept):\n    if VALUES:\n        return VALUES['text']\n    return Template(TEXT).render(kept=kept)\n\n\n"
    ),
    "a name in place of the values": rendering("'main'"),
    "a function of the code under test that reads a file": body("assert app.render(ROOT / 'vars.yml', key='kept') == '1'", before=""),
    "other values set on the templar": body(
        "templar = Templar(variables={'kept': '1'})", "with templar.set_temporary_context(available_variables=VALUES):", "    assert templar.template(TEXT) == 'a = 1'", before=""
    ),
    "a mapping the keywords may overwrite": rendering("{'kept': '1'}, **VALUES"),
    "a key a keyword sets again": rendering("{'kept': '1'}, kept=VALUES['kept']"),
    "a key an entry sets again": rendering("{'kept': '1', 'kept': VALUES['kept']}"),
    "a key another one may be": rendering("{'kept': '1', VALUES['key']: VALUES['kept']}"),
    "an object that is no template": body("assert Pages(ROOT / 'pages').render(name='main') == 'a = 1'", before="from pages import Pages\n\n\n"),
    "a class of the test with the name of a template": body(
        "assert Template(TEXT).render(name='main') == 'a = 1'",
        before="class Template:\n    def __init__(self, text):\n        self.text = text\n\n    def render(self, **values):\n        return self.text\n\n\n",
    ),
    "a mapping a decorator changes": "KEPT = {'kept': '1'}\n\n\n@patch.dict(KEPT, VALUES)\ndef test_a():\n    assert Template(TEXT).render(KEPT) == 'a = 1'\n",
    "a mapping changed by a call the test checks": rendering("values", "values = {'kept': '1'}", "assert app.fill(values) is None"),
    "a mapping changed by a call that gives something": rendering("values", "values = {'kept': '1'}", "count = app.fill(values)"),
    "a mapping changed through a list": rendering("values", "values = {'kept': '1'}", "for each in [values]:", "    each.update(VALUES)"),
    "a mapping changed below a key": rendering("values", "values = {'app': {'kept': '1'}}", "values['app'].update(VALUES)"),
    "a mapping of another test module": body("assert Template(TEXT).render(KEPT) == 'a = 1'", before="from tests.support import KEPT\n\n\n"),
    "a constant of a shared helper": body("with patch.dict(support.KEPT, VALUES):", "    assert support.show() == 'a = 1'", before="from tests import support\n\n\n"),
    "a mapping a helper with the name of a renderer changes": body(
        "values = {'kept': '1'}", "render(values)", "assert Template(TEXT).render(values) == 'a = 1'", before="def render(values):\n    values.update(VALUES)\n\n\n"
    ),
    "a constant a helper gives out": body(
        "kept().update(VALUES)", "assert Template(TEXT).render(kept()) == 'a = 1'", before="KEPT = {'kept': '1'}\n\n\ndef kept():\n    return KEPT\n\n\n"
    ),
    "a name only a function inside the test binds": body(
        "def lookup(name):", "    kept = '1'", "    return kept + name", "assert Template(TEXT).render(kept=kept) == 'a = 1'", before="kept = VALUES['kept']\n\n\n"
    ),
    "an object the code under test makes from a text": body("assert app.Pages.from_string(TEXT).render(name='main') == 'a = 1'", before=""),
    "an object of the code under test the test also uses": body(
        "pages = app.Pages()", "pages.load('x')", "assert pages.from_string(TEXT).render(name='main') == 'a = 1'", before=""
    ),
    "an object of the code under test a block opens": body(
        "with app.Pages() as pages:", "    assert pages.from_string(TEXT).render(name='main') == 'a = 1'", before=""
    ),
    "an object of the code under test in a constant": body(
        "PAGES.load('x')", "assert PAGES.from_string(TEXT).render(name='main') == 'a = 1'", before="PAGES = app.Pages()\n\n\n"
    ),
    "a constant of the code under test that makes templates": body(
        "assert ENV.from_string(TEXT).render(kept='1') == 'a = 1'", before="from app import ENV\n\n\n"
    ),
    "a template of a module the rule does not find": body(
        "assert Template(TEXT).render(kept='1') == 'a = 1'", before="from pages import Template\n\n\n"
    ),
    "a template of a module loaded by its name": body(
        "pages = importlib.import_module('pages')", "assert pages.Template(TEXT).render(kept='1') == 'a = 1'", before="import importlib\n\n\n"
    ),
    "a template the test imports inside": body(
        "from jinja2 import Template", "assert Template(TEXT).render(kept='1') == 'a = 1'", before=""
    ),
    "an object a fixture gives": "def test_a(pages):\n    assert pages.from_string(TEXT).render(name='main') == 'a = 1'\n",
    "an object a star import may give": body("assert pages.from_string(TEXT).render(name='main') == 'a = 1'", before="from tests.support import *\n\n\n"),
    "a mapping made of one with its own name": body(
        "assert Template(TEXT).render(KEPT) == 'a = 1'", before="from tests.support import *\n\nKEPT = {**KEPT, 'port': VALUES['port']}\n\n\n"
    ),
    "a keyword beside a parameter of the same name": body(
        "assert show(VALUES['kept'], kept='1') == 'a = 1'", before="def show(kept, /, **others):\n    return Template(TEXT).render(kept=kept)\n\n\n"
    ),
    "a part a helper with the name of a parser takes": body(
        "assert loads(Template(TEXT).render(kept='1')) == '1'", before="def loads(text):\n    return yaml.safe_load(text)['kept']\n\n\n"
    ),
    "a part a parser of a module the rule does not find takes": body(
        "assert loads(Template(TEXT).render(kept='1')) == '1'", before="from picks import loads\n\n\n"
    ),
    "a part an object with the name of a parser takes": "def test_a(json):\n    assert json.loads(Template(TEXT).render(kept='1')) == '1'\n",
    "a template an import and a block give the same name": body(
        "assert Template(TEXT).render(kept='1') == 'a = 1'", before="with app.pages() as Template:\n    pass\n\n\n"
    ),
    "a part a hook of a parser takes": body("assert json.loads(Template(TEXT).render(kept='1'), object_hook=app.first) == 1", before=""),
    "a value behind more names than one assertion may follow": rendering(f"kept=v{STEPS}", "v0 = '1'", *(f"v{at} = [v{at - 1}]" for at in range(1, STEPS + 1))),
    "a value behind more entries than one assertion may cost": rendering("names=[" + "VALUES, " * STEPS + "'x']"),
}
WHOLE = {
    "the text without its last line end": "text.strip() == 'a = 1'",
    "the document it holds as YAML": "yaml.safe_load(text) == {'a': 1}",
    "the document it holds": "json.loads(text) == {'a': 1}",
    "a pair of rendered texts": "(text, text) == ('a = 1', 'a = 1')",
}
PARTS = {
    "a line": "text.splitlines()[0] == 'a = 1'",
    "the lines": "text.splitlines() == ['a = 1']",
    "the lines a comprehension picks": "[line for line in text.splitlines()] == ['a = 1']",
    "an entry": "json.loads(text)['a'] == 1",
    "one text of a pair": "(text, text)[0] == 'a = 1'",
    "the keys": "list(json.loads(text)) == ['a']",
    "the keys unpacked": "[*json.loads(text)] == ['a']",
    "the length": "len(text) == 5",
    "what a regex finds": "re.findall('a = (.*)', text) == ['1']",
    "the name of a path": "Path(text).name == 'x'",
    "a file it names": "(ROOT / text).read_text() == 'x'",
    "a value of the repository beside it": "(text, VALUES['port']) == ('a = 1', '80')",
}


def flagged(source: str) -> list:
    return flagged_by(Pins, PATH, {"app.py": APP, "tests/support.py": SUPPORT, PATH: HEAD + source})


@pytest.mark.parametrize("value", sorted(OWN))
def test_a_template_rendered_with_a_value_the_test_wrote_is_silent(value):
    assert flagged(OWN[value]) == []


@pytest.mark.parametrize("value", sorted(FOREIGN))
def test_a_template_rendered_without_a_value_the_test_wrote_is_reported(value):
    assert flagged(FOREIGN[value]) == def_lines(HEAD + FOREIGN[value])


@pytest.mark.parametrize("form", sorted(WHOLE))
def test_all_of_a_rendered_text_is_silent(form):
    assert flagged(picking(WHOLE[form])) == []


@pytest.mark.parametrize("part", sorted(PARTS))
def test_a_part_of_a_rendered_text_is_reported(part):
    assert flagged(picking(PARTS[part])) == def_lines(HEAD + picking(PARTS[part]))
