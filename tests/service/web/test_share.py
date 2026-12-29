import json
import os
import time

from quality_web import access, i18n

from tests.service import webapp
from tests.service.support import Harness, ident

ALICE, BOB = "198.51.100.7", "198.51.100.8"


def submit(app, address, **extra):
    path = "/account/submit" if extra else "/submit"
    response = app.test_client(use_cookies=False).post(path, data=webapp.text_job(), headers=webapp.headers(address, **extra))
    assert response.status_code == 303
    return response.headers["Location"]


def principals(state):
    return {name.removesuffix(".json").split("-", 2)[2] for name in webapp.queued(state)}


def app_without_captcha(tmp_path):
    return webapp.build(tmp_path, access={"anonymous": True, "captcha": False})


def test_a_visitor_keeps_one_principal_over_a_restart(tmp_path):
    app, state = app_without_captcha(tmp_path)
    submit(app, ALICE)
    app, state = app_without_captcha(tmp_path)
    submit(app, ALICE)
    assert len(webapp.queued(state)) == 2
    assert len(principals(state)) == 1


def test_each_address_and_each_account_is_a_principal_of_its_own(tmp_path):
    app, state = app_without_captcha(tmp_path)
    for address in (ALICE, BOB, "2001:db8::1", "2001:db8:0:ff::1", "2001:db8:1::1"):
        submit(app, address)
    assert len(principals(state)) == 4
    for name in ("alice", "carol"):
        for address in (ALICE, BOB):
            submit(app, address, **webapp.session_cookie(webapp.login(app, name=name)))
    assert len(principals(state)) == 6
    for address in (ALICE, BOB):
        submit(app, address, **webapp.session_cookie(webapp.login(app, name="dora", member=True)))
    assert len(principals(state)) == 7


def test_an_account_never_shares_with_an_address_of_the_same_text():
    assert access.principal(b"secret", "address", ALICE) == access.principal(b"secret", "address", ALICE)
    assert access.principal(b"secret", "address", ALICE) != access.principal(b"secret", "account", ALICE)


def test_a_job_file_names_neither_the_address_nor_the_account(tmp_path):
    app, state = app_without_captcha(tmp_path)
    submit(app, ALICE)
    submit(app, ALICE, **webapp.session_cookie(webapp.login(app, name="canary-user")))
    files = {path.name: path.read_text(encoding="utf-8") for path in (state / "spool").iterdir()}
    assert len(files) == 2
    assert not any(personal in text for name, text in files.items() for text in (name, text) for personal in (ALICE, "canary-user"))


def test_a_visitor_at_their_share_does_not_stop_the_next_one(tmp_path):
    harness = Harness(tmp_path)
    limits = harness.config["limits"]
    limits.update(state_inodes=160, state_bytes=16_000_000)
    limits["report_percent"]["anonymous"], limits["principal_percent"]["anonymous"] = 50, 10
    app, _state = app_without_captcha(tmp_path)
    links = [submit(app, address) for address in (ALICE, ALICE, ALICE)]
    harness.run()
    links.append(submit(app, BOB))
    harness.run()
    pages = [app.test_client(use_cookies=False).get(link, headers=webapp.headers()) for link in links]
    assert sorted(page.status_code for page in pages[:3]) == [200, 200, 404]
    assert pages[3].status_code == 200


def test_a_report_that_found_no_room_says_when_to_try_again_and_not_that_nothing_was_scanned(tmp_path):
    app, state = app_without_captcha(tmp_path)
    for number, reason in ((1, "report storage full"), (2, "timeout")):
        report = {"status": "failed", "reason": reason, "finished": 0}
        (state / "reports" / f"{ident(number)}.json").write_text(json.dumps(report), encoding="utf-8")
    full, timeout = (app.test_client(use_cookies=False).get(f"/r/{ident(number)}", headers=webapp.headers()).get_data(as_text=True) for number in (1, 2))
    hours = app.extensions["quality"]["settings"]["limits"]["retention_hours"]
    assert i18n.SOURCE["report.storage_full"].format(hours=hours) in full
    assert i18n.SOURCE["report.not_scanned"] not in full
    assert i18n.SOURCE["report.not_scanned"] in timeout


def test_a_report_is_gone_after_its_hours_though_the_launcher_did_not_run(tmp_path):
    app, state = app_without_captcha(tmp_path)
    client = app.test_client(use_cookies=False)
    kept = app.extensions["quality"]["settings"]["limits"]["retention_hours"] * 3600
    path = state / "reports" / f"{ident(1)}.json"
    path.write_text(json.dumps({"status": "failed", "reason": "timeout", "finished": 0}), encoding="utf-8")
    seen = []
    for age in (kept - 60, kept + 60):
        os.utime(path, (time.time() - age, time.time() - age))
        seen.append(client.get(f"/r/{ident(1)}", headers=webapp.headers()).status_code)
    assert seen == [200, 404]


def test_a_scan_at_its_limit_shows_what_was_open_as_text(tmp_path):
    app, state = app_without_captcha(tmp_path)
    report = {"status": "failed", "reason": "timeout after 570 seconds, still open: rule clean.comment at <b>.py", "finished": 0}
    (state / "reports" / f"{ident(1)}.json").write_text(json.dumps(report), encoding="utf-8")
    page = app.test_client(use_cookies=False).get(f"/r/{ident(1)}", headers=webapp.headers()).get_data(as_text=True)
    assert "rule clean.comment at &lt;b&gt;.py" in page


def test_a_report_shows_the_day_of_its_scan_and_one_without_a_scan_shows_none(tmp_path):
    app, state = app_without_captcha(tmp_path)
    done = json.loads(webapp.store_report(state, 1)) | {"finished": 1796083199, "database": {"updated": "2026-11-28", "digest": None}}
    failed = {"status": "failed", "reason": "timeout", "finished": 1796083199}
    pages = []
    for number, report in ((1, done), (2, failed)):
        (state / "reports" / f"{ident(number)}.json").write_text(json.dumps(report), encoding="utf-8")
        pages.append(app.test_client(use_cookies=False).get(f"/r/{ident(number)}", headers=webapp.headers()).get_data(as_text=True))
    title = i18n.SOURCE["report.title"]
    assert f"<h1>{title} <time>2026-11-30</time></h1>" in pages[0]
    assert f"<h1>{title}</h1>" in pages[1]
