import ast
import gettext
import importlib.util
import shutil
from pathlib import Path

import pytest
import yaml
from flask import abort, template_rendered, url_for
from jinja2 import nodes
from quality_web import ERRORS, i18n

from tests.service.support import ROOT, ident
from tests.service.webapp import build, headers

PACKAGE = Path(i18n.__file__).parent
ARABIC = "فحص جودة الشيفرة"


class Catalog(gettext.NullTranslations):
    def __init__(self, texts):
        super().__init__()
        self.texts = texts

    def pgettext(self, context, message):
        if context in self.texts:
            return self.texts[context]
        return super().pgettext(context, message)


def tagged(code):
    return Catalog({f"{i18n.DOMAIN}:{key}": f"[{code}] {text}" for key, text in i18n.SOURCE.items()})


def with_languages(tmp_path):
    app, _state = build(tmp_path)
    app.extensions["quality"]["languages"].update(fr=(tagged("fr"), "ltr"), ar=(tagged("ar"), "rtl"))
    return app


def page(app, path, **extra):
    response = app.test_client(use_cookies=False).get(path, headers=headers(**extra))
    assert response.status_code == 200
    return response


def template_keys(environment):
    """
    Args:
        environment: Jinja environment of the web app.

    Yields:
        (template name, key) of every call of t() in its templates, the key None where the template computes it.
    """
    for name in environment.list_templates(extensions=["html", "j2"]):
        tree = environment.parse(environment.loader.get_source(environment, name)[0])
        for call in tree.find_all(nodes.Call):
            if isinstance(call.node, nodes.Name) and call.node.name == "t":
                yield name, call.args[0].value if isinstance(call.args[0], nodes.Const) else None


def code_keys():
    """
    Yields:
        Every key written out where the Python code translates one or hands it to a template.
    """
    for path in sorted(PACKAGE.glob("*.py")):
        for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(call, ast.Call):
                name = ast.unparse(call.func).rpartition(".")[2]
                keys = [word.value for word in call.keywords if name == "render_template" and word.arg == "key"]
                keys += call.args[:1] if name == "translate" else []
                yield from (key.value for key in keys if isinstance(key, ast.Constant))


def served_keys(app, state, monkeypatch):
    """
    Returns:
        (keys, template names) the pages ask for and render whose templates or handlers compute a key: a waiting scan, a running one and each error.
    """
    asked, rendered = set(), set()
    translate = i18n.translate

    def record(key, **values):
        asked.add(key)
        return translate(key, **values)

    def note(_app, template, **_context):
        rendered.add(template.name)

    monkeypatch.setattr(i18n, "translate", record)
    app.add_url_rule("/error/<int:code>", view_func=abort)
    (state / "spool" / f"2-{ident(1)}.json").touch()
    (state / "reports" / f"{ident(2)}.running").touch()
    client = app.test_client(use_cookies=False)
    answers = {f"/r/{ident(1)}": 200, f"/r/{ident(2)}": 200} | {f"/error/{code}": code for code in ERRORS}
    with template_rendered.connected_to(note, app):
        assert {path: client.get(path, headers=headers()).status_code for path in answers} == answers
    return asked, rendered


def test_the_pages_ask_for_exactly_the_texts_of_the_source(tmp_path, monkeypatch):
    app, state = build(tmp_path)
    found = list(template_keys(app.jinja_env))
    asked, rendered = served_keys(app, state, monkeypatch)
    computing = {name for name, key in found if key is None}
    assert computing
    assert computing <= rendered
    written = {key for _name, key in found if key is not None}
    assert written.union(code_keys(), asked) == set(i18n.SOURCE)


def test_the_web_service_reads_the_source_as_yaml_does():
    source = i18n.LOCALE / f"{i18n.DOMAIN}.yml"
    assert yaml.safe_load(source.read_text(encoding="utf-8")) == i18n.SOURCE


def test_the_source_may_hold_comments_and_escaped_characters(tmp_path):
    source = tmp_path / "quality.yml"
    source.write_text('# nocheck: untranslatable\nbrand: "say \\"hi\\": \\u00e9"\n\nnav.login: "# in"\n', encoding="utf-8")
    assert i18n.read_source(source) == {"brand": 'say "hi": é', "nav.login": "# in"}


@pytest.mark.parametrize("line", ["brand", "brand: Back", 'brand: "\\q"', '"brand": "Back",', 'nav.login: "Again"'])
def test_a_wrong_line_of_the_source_is_named(tmp_path, line):
    source = tmp_path / "quality.yml"
    source.write_text(f'nav.login: "Log in"\n{line}\n', encoding="utf-8")
    with pytest.raises(ValueError, match=r"quality\.yml:2: "):
        i18n.read_source(source)


def test_the_catalogs_are_read_at_the_root_of_a_checkout_and_beside_the_code_in_the_image(tmp_path):
    assert ROOT / "locale" == i18n.LOCALE
    assert list(i18n.LOCALE.glob(f"*/LC_MESSAGES/{i18n.DOMAIN}.po"))
    package = tmp_path / "app" / "quality_web"
    (package / "locale").mkdir(parents=True)
    for source, copy in ((i18n.__file__, "i18n.py"), (i18n.LOCALE / f"{i18n.DOMAIN}.yml", f"locale/{i18n.DOMAIN}.yml")):
        shutil.copyfile(source, package / copy)
    spec = importlib.util.spec_from_file_location("image_i18n", package / "i18n.py")
    shipped = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shipped)
    assert (package / "locale", i18n.SOURCE) == (shipped.LOCALE, shipped.SOURCE)


def test_complete_requires_every_message_with_its_placeholders():
    full = {f"{i18n.DOMAIN}:{key}": text for key, text in i18n.SOURCE.items()}
    assert i18n.complete(Catalog(dict(full))) == list(i18n.SOURCE.values())
    missing = dict(full)
    missing.pop(f"{i18n.DOMAIN}:brand")
    assert i18n.complete(Catalog(missing)) is None
    renamed = {**full, f"{i18n.DOMAIN}:index.file": "{size} KiB"}
    assert i18n.complete(Catalog(renamed)) is None


def test_direction_follows_the_script():
    assert i18n.direction([ARABIC, "quality"]) == "rtl"
    assert i18n.direction(["Quality check"]) == "ltr"


def test_english_is_the_only_language_without_compiled_catalogs(tmp_path):
    app, _state = build(tmp_path)
    assert sorted(app.extensions["quality"]["languages"]) == [i18n.DEFAULT]
    body = page(app, "/", **{"Accept-Language": "fr"}).get_data(as_text=True)
    assert '<html lang="en" dir="ltr">' in body
    assert 'name="lang"' not in body


def test_accept_language_picks_the_interface_language(tmp_path):
    response = page(with_languages(tmp_path), "/", **{"Accept-Language": "fr-CH, de;q=0.5"})
    body = response.get_data(as_text=True)
    assert '<html lang="fr" dir="ltr">' in body
    assert "[fr] Static quality scan" in body
    assert "lang=fr" not in body.split("<main>")[0]
    assert "Accept-Language" in response.headers["Vary"]


def test_lang_parameter_wins_and_follows_every_link(tmp_path):
    body = page(with_languages(tmp_path), "/?lang=ar", **{"Accept-Language": "fr"}).get_data(as_text=True)
    assert '<html lang="ar" dir="rtl">' in body
    assert 'href="/privacy?lang=ar"' in body
    assert 'action="/submit?lang=ar"' in body


def test_report_links_stay_language_free(tmp_path):
    app = with_languages(tmp_path)
    with app.test_request_context("/?lang=ar", headers=headers()):
        i18n.choose_language()
        assert url_for("pages.report", job_id="abc") == "/r/abc"
        assert url_for("pages.notices") == "/notices?lang=ar"


def test_unknown_lang_parameter_falls_back_to_accept_language(tmp_path):
    body = page(with_languages(tmp_path), "/?lang=xx", **{"Accept-Language": "fr"}).get_data(as_text=True)
    assert '<html lang="fr" dir="ltr">' in body
    assert "lang=xx" not in body


def test_placeholder_values_are_escaped(tmp_path):
    app = with_languages(tmp_path)
    with app.test_request_context("/?lang=fr", headers=headers()):
        i18n.choose_language()
        assert i18n.translate("report.failed", reason="<b>") == "[fr] Not checked: &lt;b&gt;."


def legal_body(page, language):
    marker = f'<div lang="{language}" dir="ltr">'
    assert marker in page
    return page.split(marker)[1].split("</main>")[0]


def test_legal_pages_stay_authored(tmp_path):
    app = with_languages(tmp_path)
    english = page(app, "/privacy?lang=en").get_data(as_text=True)
    french = page(app, "/privacy?lang=fr").get_data(as_text=True)
    german = page(app, "/privacy?lang=de", **{"Accept-Language": "fr"}).get_data(as_text=True)
    assert "[fr] This page exists in English and German only." in french
    assert legal_body(french, "en") == legal_body(english, "en")
    assert legal_body(german, "de")
    assert "This page exists in English and German only." not in english + german
