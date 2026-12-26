import importlib
import json
import re
import threading
import time

import pytest
from quality_web.pages import VIEW_BYTES

from tests.service.support import ACCEPTED_URLS, REJECTED_URLS
from tests.service.webapp import (
    build,
    headers,
    login,
    queued,
    session_cookie,
    solve,
    text_job,
)

pages_module = importlib.import_module("quality_web.pages")
ANONYMOUS_OFF = {"access": {"anonymous": False, "captcha": True}}
CAPTCHA_OFF = {"access": {"anonymous": True, "captcha": False}}


def limits(**values):
    base = {
        "anonymous_per_ip_hour": 100,
        "anonymous_hourly_total": 100,
        "per_host_hour": 100,
        "registered_per_user_hour": 100,
        "login_per_ip_hour": 100,
        "logout_per_ip_hour": 100,
        "report_views_per_ip_hour": 100,
    }
    return {"rate_limits": {**base, **values}}


def challenge_of(client):
    page = client.get("/", headers=headers()).get_data(as_text=True)
    found = re.search(r'challenge="([^"]+)"', page)
    return found.group(1).replace("&#34;", '"').replace("&quot;", '"')


@pytest.mark.parametrize(("url", "status"), [*((url, 303) for url in ACCEPTED_URLS), *((url, 400) for url in REJECTED_URLS)])
def test_url_validation_through_the_form(tmp_path, url, status):
    app, state = build(tmp_path, **CAPTCHA_OFF)
    client = app.test_client(use_cookies=False)
    assert client.post("/submit", data={"kind": "url", "url": url}, headers=headers()).status_code == status
    assert len(queued(state)) == (status == 303)


def test_missing_real_ip(tmp_path):
    app, _state = build(tmp_path)
    assert app.test_client(use_cookies=False).get("/").status_code == 400


def test_anonymous_needs_captcha(tmp_path):
    app, state = build(tmp_path)
    client = app.test_client(use_cookies=False)
    assert client.post("/submit", data=text_job(), headers=headers()).status_code == 403
    assert client.post("/submit", data=text_job(altcha="bm9wZQ=="), headers=headers()).status_code == 403
    payload = solve(challenge_of(client))
    assert client.post("/submit", data=text_job(altcha=payload), headers=headers()).status_code == 303
    assert client.post("/submit", data=text_job(altcha=payload), headers=headers()).status_code == 403
    assert len(queued(state)) == 1


def test_expired_captcha_refused(tmp_path, monkeypatch):
    app, state = build(tmp_path)
    client = app.test_client(use_cookies=False)
    payload = solve(challenge_of(client))
    later = time.time() + 3600
    monkeypatch.setattr(time, "time", lambda: later)
    assert client.post("/submit", data=text_job(altcha=payload), headers=headers()).status_code == 403
    assert queued(state) == []


def test_captcha_switch(tmp_path):
    app, state = build(tmp_path, **CAPTCHA_OFF, **limits(anonymous_per_ip_hour=1))
    client = app.test_client(use_cookies=False)
    page = client.get("/", headers=headers()).get_data(as_text=True)
    assert "altcha" not in page
    assert client.post("/submit", data=text_job(), headers=headers()).status_code == 303
    assert client.post("/submit", data=text_job(), headers=headers()).status_code == 429
    assert len(queued(state)) == 1


def test_registration_required(tmp_path):
    app, state = build(tmp_path, **ANONYMOUS_OFF)
    client = app.test_client(use_cookies=False)
    assert "<form" not in client.get("/", headers=headers()).get_data(as_text=True)
    assert client.post("/submit", data=text_job(), headers=headers()).status_code == 403
    token = login(app)
    response = client.post("/account/submit", data=text_job(), headers=headers(**session_cookie(token)))
    assert response.status_code == 303
    assert [name[0] for name in queued(state)] == ["1"]


def test_registered_rate_limit(tmp_path):
    app, _state = build(tmp_path, **limits(registered_per_user_hour=2))
    client = app.test_client(use_cookies=False)
    cookie = session_cookie(login(app))
    page = client.get("/account/", headers=headers(**cookie)).get_data(as_text=True)
    assert "altcha" not in page
    codes = [client.post("/account/submit", data=text_job(), headers=headers(**cookie)).status_code for _ in range(3)]
    assert codes == [303, 303, 429]


def test_anonymous_rate_limit(tmp_path):
    app, _state = build(tmp_path, **CAPTCHA_OFF, **limits(anonymous_per_ip_hour=1))
    client = app.test_client(use_cookies=False)
    assert client.post("/submit", data=text_job(), headers=headers("198.51.100.1")).status_code == 303
    assert client.post("/submit", data=text_job(), headers=headers("198.51.100.1")).status_code == 429
    assert client.post("/submit", data=text_job(), headers=headers("198.51.100.2")).status_code == 303
    assert client.post("/submit", data=text_job(), headers=headers("2001:db8::1")).status_code == 303
    assert client.post("/submit", data=text_job(), headers=headers("2001:db8::ffff")).status_code == 429


def test_anonymous_hourly_total(tmp_path):
    app, _state = build(tmp_path, **CAPTCHA_OFF, **limits(anonymous_hourly_total=2))
    client = app.test_client(use_cookies=False)
    codes = [
        client.post("/submit", data=text_job(), headers=headers(f"198.51.100.{index}")).status_code
        for index in range(1, 4)
    ]
    assert codes == [303, 303, 429]
    cookie = session_cookie(login(app, member=True))
    assert client.post("/account/submit", data=text_job(), headers=headers(**cookie)).status_code == 303


def test_target_host_limit(tmp_path):
    app, _state = build(tmp_path, **CAPTCHA_OFF, **limits(per_host_hour=1))
    client = app.test_client(use_cookies=False)
    job = {"kind": "url", "url": "https://example.org/a/b"}
    assert client.post("/submit", data=job, headers=headers("198.51.100.1")).status_code == 303
    assert client.post("/submit", data=job, headers=headers("198.51.100.2")).status_code == 429
    other = {"kind": "url", "url": "https://example.net/a/b"}
    assert client.post("/submit", data=other, headers=headers("198.51.100.3")).status_code == 303


def test_anonymous_queue_cap(tmp_path):
    app, _state = build(tmp_path, **CAPTCHA_OFF)
    app.extensions["quality"]["settings"]["limits"]["anonymous_queue"] = 1
    client = app.test_client(use_cookies=False)
    assert client.post("/submit", data=text_job(), headers=headers("198.51.100.1")).status_code == 303
    assert client.post("/submit", data=text_job(), headers=headers("198.51.100.2")).status_code == 429
    cookie = session_cookie(login(app, member=True))
    assert client.post("/account/submit", data=text_job(), headers=headers(**cookie)).status_code == 303


def test_registered_queue_cap(tmp_path):
    app, _state = build(tmp_path)
    app.extensions["quality"]["settings"]["limits"]["registered_queue"] = 1
    client = app.test_client(use_cookies=False)
    registered = [session_cookie(login(app, name=name)) for name in ("alice", "bob")]
    codes = [client.post("/account/submit", data=text_job(), headers=headers(**cookie)).status_code for cookie in registered]
    assert codes == [303, 429]
    cookie = session_cookie(login(app, name="carol", member=True))
    assert client.post("/account/submit", data=text_job(), headers=headers(**cookie)).status_code == 303


def test_member_no_quota(tmp_path):
    app, state = build(tmp_path, **limits(registered_per_user_hour=1, anonymous_hourly_total=1))
    client = app.test_client(use_cookies=False)
    cookie = session_cookie(login(app, member=True))
    codes = {client.post("/account/submit", data=text_job(), headers=headers(**cookie)).status_code for _ in range(5)}
    assert codes == {303}
    assert [name[0] for name in queued(state)] == ["0"] * 5


def test_forged_identity(tmp_path):
    app, _state = build(tmp_path, **ANONYMOUS_OFF)
    client = app.test_client(use_cookies=False)
    forged = headers(
        **{"X-Forwarded-User": "admin", "X-Forwarded-Groups": "/roles/web-app-cst-quality-check/member"},
        **session_cookie("unknown"),
    )
    assert client.post("/account/submit", data=text_job(), headers=forged).status_code == 403
    assert client.get("/account/", headers=forged).status_code == 302


def test_foreign_origin_refused(tmp_path):
    app, state = build(tmp_path)
    client = app.test_client(use_cookies=False)
    cookie = session_cookie(login(app, member=True))
    foreign = {**headers(**cookie), "Origin": "https://evil.example"}
    assert client.post("/account/submit", data=text_job(), headers=foreign).status_code == 403
    assert queued(state) == []


def test_null_origin_counts_only_from_the_same_origin(tmp_path):
    app, state = build(tmp_path)
    client = app.test_client(use_cookies=False)
    cookie = session_cookie(login(app, member=True))
    bare = {**headers(**cookie), "Origin": "null"}
    for refused in (bare, {**bare, "Sec-Fetch-Site": "cross-site"}):
        assert client.post("/account/submit", data=text_job(), headers=refused).status_code == 403
    assert queued(state) == []
    own = {**bare, "Sec-Fetch-Site": "same-origin"}
    assert client.post("/account/submit", data=text_job(), headers=own).status_code == 303
    assert len(queued(state)) == 1


def test_session_expires(tmp_path):
    app, _state = build(tmp_path)
    client = app.test_client(use_cookies=False)
    cookie = session_cookie(login(app, member=True, created=time.time() - 9 * 3600))
    assert client.post("/account/submit", data=text_job(), headers=headers(**cookie)).status_code == 403


def test_expired_sessions_and_past_counters_leave_memory(tmp_path):
    app, _state = build(tmp_path)
    expired = login(app, name="old", created=time.time() - 9 * 3600)
    live = login(app, name="new")
    limiter = app.extensions["quality"]["limiter"]
    stale = ("address", "past-hour", 0)
    limiter.counts[stale] = 1
    assert app.test_client(use_cookies=False).get("/healthz", headers=headers()).status_code == 200
    sessions = app.extensions["quality"]["login"].sessions
    assert expired not in sessions and live in sessions
    assert stale not in limiter.counts


def test_anonymous_visit_sets_no_cookie(tmp_path):
    app, _state = build(tmp_path)
    response = app.test_client(use_cookies=False).get("/", headers=headers())
    assert "Set-Cookie" not in response.headers


def test_report_link(tmp_path):
    app, state = build(tmp_path, **CAPTCHA_OFF)
    client = app.test_client(use_cookies=False)
    response = client.post("/submit", data=text_job(), headers=headers())
    job_id = response.headers["Location"].rsplit("/", 1)[-1]
    assert re.fullmatch(r"[0-9a-f]{32}", job_id)
    pending = client.get(f"/r/{job_id}", headers=headers())
    assert pending.status_code == 200
    assert 'http-equiv="refresh"' in pending.get_data(as_text=True)
    assert "The scan is queued." in pending.get_data(as_text=True)
    for path in (state / "spool").iterdir():
        path.unlink()
    (state / "reports" / f"{job_id}.running").write_text("", encoding="utf-8")
    assert "The scan is running." in client.get(f"/r/{job_id}", headers=headers()).get_data(as_text=True)
    unknown = client.get(f"/r/{'0' * 32}", headers=headers())
    assert unknown.status_code == 404
    assert unknown.headers["Referrer-Policy"] == "no-referrer"
    assert "noindex" in unknown.headers["X-Robots-Tag"]
    assert client.get("/r/", headers=headers()).status_code == 404
    assert client.get("/r/../spool", headers=headers()).status_code == 404


def test_report_escaped(tmp_path):
    app, state = build(tmp_path)
    finding = {
        "rule": "coding.unused-import",
        "path": "<script>alert(1)</script>.py",
        "line": 1,
        "severity": "medium",
        "summary": "Imported name is never used",
        "value": None,
        "commit": None,
    }
    result = {"findings": [finding], "ignored": [], "nocheck": [], "unchecked": [], "notes": [], "incomplete": []}
    result["parse_incomplete"] = []
    document = {"status": "done", "reason": None, "kind": "file", "commit": None, "history": None}
    document.update(quality="local", database=None, result=result, finished=0)
    job_id = "a" * 32
    (state / "reports" / f"{job_id}.json").write_text(json.dumps(document), encoding="utf-8")
    page = app.test_client(use_cookies=False).get(f"/r/{job_id}", headers=headers()).get_data(as_text=True)
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page
    assert "<a href" not in page.split("<main>")[1].split("</main>")[0]


def test_report_without_digest(tmp_path):
    app, state = build(tmp_path)
    keys = ("findings", "ignored", "nocheck", "unchecked", "notes", "incomplete", "parse_incomplete")
    document = {"status": "done", "reason": None, "kind": "url", "commit": "0123abc", "history": None, "quality": "local"}
    document.update(database={"updated": 1794490239}, result={key: [] for key in keys}, finished=0)
    (state / "reports" / f"{'c' * 32}.json").write_text(json.dumps(document), encoding="utf-8")
    page = app.test_client(use_cookies=False).get(f"/r/{'c' * 32}", headers=headers()).get_data(as_text=True)
    assert "<dd>updated 1794490239</dd>" in page
    assert "digest" not in page


def test_report_lists_files_that_were_not_fully_parsed(tmp_path):
    app, state = build(tmp_path)
    keys = ("findings", "ignored", "nocheck", "unchecked", "notes", "incomplete")
    document = {"status": "done", "reason": None, "kind": "url", "commit": "0123abc", "history": None, "quality": "local"}
    result = {key: [] for key in keys} | {"parse_incomplete": ["gap.ts", "<b>x</b>.js"]}
    document.update(database=None, result=result, finished=0)
    (state / "reports" / f"{'e' * 32}.json").write_text(json.dumps(document), encoding="utf-8")
    page = app.test_client(use_cookies=False).get(f"/r/{'e' * 32}", headers=headers()).get_data(as_text=True)
    unchecked = page.split("Not checked</h2>")[1].split("</ul>")[0]
    assert "<li><code>gap.ts</code> could not be fully parsed, so rules may have missed findings in it.</li>" in unchecked
    assert "&lt;b&gt;x&lt;/b&gt;.js" in unchecked


def test_report_lists_files_a_tool_read_only_in_part(tmp_path):
    app, state = build(tmp_path)
    keys = ("findings", "ignored", "nocheck", "unchecked", "incomplete")
    notes = ["parse incomplete: lock/<b>big</b>.lock", "unchecked: src/a.py: scancode timed out", "vulnerability database: 2026-12-06 abc"]
    result = {key: [] for key in keys} | {"notes": notes, "parse_incomplete": ["gap.ts", "lock/<b>big</b>.lock"]}
    document = {"status": "done", "reason": None, "kind": "url", "commit": "0123abc", "history": None, "quality": "local"}
    document.update(database=None, result=result, finished=0)
    (state / "reports" / f"{'f' * 32}.json").write_text(json.dumps(document), encoding="utf-8")
    page = app.test_client(use_cookies=False).get(f"/r/{'f' * 32}", headers=headers()).get_data(as_text=True)
    unchecked = page.split("Not checked</h2>")[1].split("</ul>")[0]
    assert unchecked.count("&lt;b&gt;big&lt;/b&gt;.lock") == 1
    assert "<li><code>gap.ts</code> could not be fully parsed" in unchecked
    assert "<li><code>src/a.py: scancode timed out</code></li>" in unchecked
    assert "vulnerability database" not in unchecked


def test_report_views_are_limited_per_address(tmp_path):
    app, state = build(tmp_path, **limits(report_views_per_ip_hour=2))
    keys = ("findings", "ignored", "nocheck", "unchecked", "notes", "incomplete", "parse_incomplete")
    document = {"status": "done", "reason": None, "kind": "url", "commit": "0123abc", "history": None, "quality": "local"}
    document.update(database=None, result={key: [] for key in keys}, finished=0)
    (state / "reports" / f"{'1' * 32}.json").write_text(json.dumps(document), encoding="utf-8")
    (state / "reports" / f"{'2' * 32}.running").write_text("", encoding="utf-8")
    client = app.test_client(use_cookies=False)
    statuses = [client.get(f"/r/{'1' * 32}", headers=headers()).status_code for _ in range(3)]
    assert statuses == [200, 200, 429]
    assert client.get(f"/r/{'1' * 32}", headers=headers(address="203.0.113.8")).status_code == 200
    line = ("2001:db8::1", "2001:db8:0:ff::1", "2001:db8:0:fe::1", "2001:db8:1::1")
    assert [client.get(f"/r/{'1' * 32}", headers=headers(address=address)).status_code for address in line] == [200, 200, 429, 200]
    for _ in range(5):
        assert client.get(f"/r/{'2' * 32}", headers=headers()).status_code == 200
        assert client.get(f"/r/{'3' * 32}", headers=headers()).status_code == 404


def test_report_published_after_the_early_check_still_counts_once(tmp_path, monkeypatch):
    app, state = build(tmp_path, **limits(report_views_per_ip_hour=2))
    document = {"status": "failed", "reason": "timeout", "finished": 0}
    (state / "reports" / f"{'1' * 32}.json").write_text(json.dumps(document), encoding="utf-8")
    monkeypatch.setattr(app.extensions["quality"]["spool"], "stored", lambda _job_id: None)
    client = app.test_client(use_cookies=False)
    statuses = [client.get(f"/r/{'1' * 32}", headers=headers()).status_code for _ in range(3)]
    assert statuses == [200, 200, 429]


def test_a_large_report_takes_one_more_view_per_full_view_bytes(tmp_path):
    app, state = build(tmp_path, **limits(report_views_per_ip_hour=3))
    keys = ("findings", "ignored", "nocheck", "unchecked", "incomplete", "parse_incomplete")
    document = {"status": "done", "reason": None, "kind": "url", "commit": "0123abc", "history": None, "quality": "local"}
    document.update(database=None, result={key: [] for key in keys} | {"notes": ["n" * 2 * VIEW_BYTES]}, finished=0)
    (state / "reports" / f"{'1' * 32}.json").write_text(json.dumps(document), encoding="utf-8")
    client = app.test_client(use_cookies=False)
    statuses = [client.get(f"/r/{'1' * 32}", headers=headers()).status_code for _ in range(2)]
    assert statuses == [200, 429]
    assert client.get(f"/r/{'1' * 32}", headers=headers(address="203.0.113.8")).status_code == 200


class HeldRenders:
    def __init__(self, held):
        self.held = held
        self.active = self.peak = 0
        self.changed = threading.Condition()
        self.release = threading.Event()

    def render(self, *_template, **_values):
        with self.changed:
            self.active += 1
            self.peak = max(self.peak, self.active)
            self.changed.notify_all()
            hold = self.active <= self.held
        if hold:
            self.release.wait(10)
        with self.changed:
            self.active -= 1
        return "rendered"


def test_report_renders_beyond_the_cap_are_refused_while_the_others_run(tmp_path, monkeypatch):
    app, state = build(tmp_path)
    cap = app.extensions["quality"]["settings"]["limits"]["report_renders"]
    document = {"status": "failed", "reason": "timeout", "finished": 0}
    (state / "reports" / f"{'1' * 32}.json").write_text(json.dumps(document), encoding="utf-8")
    renders = HeldRenders(cap)
    monkeypatch.setattr(importlib.import_module("quality_web.pages"), "stream_template", renders.render)
    statuses = []

    def view():
        statuses.append(app.test_client(use_cookies=False).get(f"/r/{'1' * 32}", headers=headers()).status_code)

    workers = [threading.Thread(target=view) for _ in range(cap)]
    for worker in workers:
        worker.start()
    with renders.changed:
        assert renders.changed.wait_for(lambda: renders.active == cap, timeout=10)
    extra = app.test_client(use_cookies=False).get(f"/r/{'1' * 32}", headers=headers()).status_code
    renders.release.set()
    for worker in workers:
        worker.join()
    assert (extra, renders.peak, statuses) == (429, cap, [200] * cap)


def test_report_lists_switched_off_tools(tmp_path):
    app, state = build(tmp_path)
    keys = ("findings", "ignored", "nocheck", "unchecked", "incomplete", "parse_incomplete")
    bot = "not_covered: repo.bots.missing-config: no github.com remote, so the GitHub bots do not apply"
    notes = ["vulnerability database: 2026-12-06 abc", bot, "not_covered: tool gitleaks: no <b>secrets</b>: ever"]
    document = {"status": "done", "reason": None, "kind": "url", "commit": "0123abc", "history": None, "quality": "local"}
    document.update(database=None, result={**{key: [] for key in keys}, "notes": notes}, finished=0)
    (state / "reports" / f"{'d' * 32}.json").write_text(json.dumps(document), encoding="utf-8")
    page = app.test_client(use_cookies=False).get(f"/r/{'d' * 32}", headers=headers()).get_data(as_text=True)
    exclusions = page.split("Applied exclusions</h2>")[1].split("</ul>")[0]
    assert "<li><code>gitleaks</code> off for the whole project: no &lt;b&gt;secrets&lt;/b&gt;: ever</li>" in exclusions
    assert "None." not in exclusions
    assert "vulnerability database" not in exclusions
    assert "repo.bots" not in exclusions


def test_report_lists_rules_a_missing_tool_left_unchecked(tmp_path):
    app, state = build(tmp_path)
    keys = ("findings", "ignored", "nocheck", "unchecked", "incomplete", "parse_incomplete")
    notes = ["not_covered: test.declares-inputs: <b>passledger</b> not on PATH", "not_covered: tool gitleaks: off"]
    document = {"status": "done", "reason": None, "kind": "url", "commit": "0123abc", "history": None, "quality": "local"}
    document.update(database=None, result={**{key: [] for key in keys}, "notes": notes}, finished=0)
    (state / "reports" / f"{'f' * 32}.json").write_text(json.dumps(document), encoding="utf-8")
    page = app.test_client(use_cookies=False).get(f"/r/{'f' * 32}", headers=headers()).get_data(as_text=True)
    unchecked = page.split("Not checked</h2>")[1].split("</ul>")[0]
    assert unchecked.count("<li>") == 1
    assert "<code>test.declares-inputs</code>" in unchecked
    assert "&lt;b&gt;passledger&lt;/b&gt; not on PATH" in unchecked
    assert "gitleaks" not in unchecked


def test_every_template_escapes(tmp_path):
    app, _state = build(tmp_path)
    environment = app.jinja_env
    names = environment.list_templates()
    assert names and all(name.endswith((".html.j2", ".html")) for name in names)
    chosen = environment.autoescape
    assert all(chosen(name) if callable(chosen) else chosen for name in names)


def test_failed_report_shows_not_checked(tmp_path):
    app, state = build(tmp_path)
    job_id = "b" * 32
    report = {"status": "failed", "reason": "timeout", "finished": 0}
    (state / "reports" / f"{job_id}.json").write_text(json.dumps(report), encoding="utf-8")
    page = app.test_client(use_cookies=False).get(f"/r/{job_id}", headers=headers()).get_data(as_text=True)
    assert "Not checked: timeout." in page
    assert "finding" not in page


def test_upload_limit(tmp_path):
    app, state = build(tmp_path, **CAPTCHA_OFF)
    app.extensions["quality"]["settings"]["limits"]["upload_bytes"] = 10
    client = app.test_client(use_cookies=False)
    response = client.post("/submit", data=text_job(text="x" * 11), headers=headers())
    assert response.status_code == 413
    assert queued(state) == []


@pytest.mark.needs("a user bound by file modes")
def test_spool_full(tmp_path):
    app, state = build(tmp_path, **CAPTCHA_OFF)
    (state / "spool").chmod(0o500)
    try:
        response = app.test_client(use_cookies=False).post("/submit", data=text_job(), headers=headers())
    finally:
        (state / "spool").chmod(0o700)
    assert response.status_code == 429


def test_report_page_renders_once_for_many_views_of_one_stored_report(tmp_path, monkeypatch):
    app, state = build(tmp_path, **limits(report_views_per_ip_hour=1000))
    document = {"status": "failed", "reason": "timeout", "finished": 0}
    path = state / "reports" / f"{'1' * 32}.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    renders = []
    original = pages_module.stream_template
    monkeypatch.setattr(pages_module, "stream_template", lambda name, **context: renders.append(name) or original(name, **context))
    client = app.test_client(use_cookies=False)
    for _ in range(20):
        assert client.get(f"/r/{'1' * 32}", headers=headers()).status_code == 200
    assert renders == ["report.html.j2"]
    path.write_text(json.dumps({**document, "reason": "invalid report"}), encoding="utf-8")
    assert client.get(f"/r/{'1' * 32}", headers=headers()).status_code == 200
    assert renders == ["report.html.j2", "report.html.j2"]


def test_report_page_cache_separates_an_explicit_language_choice(tmp_path):
    app, state = build(tmp_path, **limits(report_views_per_ip_hour=1000))
    document = {"status": "failed", "reason": "timeout", "finished": 0}
    (state / "reports" / f"{'1' * 32}.json").write_text(json.dumps(document), encoding="utf-8")
    client = app.test_client(use_cookies=False)
    implicit = client.get(f"/r/{'1' * 32}", headers=headers(**{"Accept-Language": "en"})).get_data(as_text=True)
    explicit = client.get(f"/r/{'1' * 32}?lang=en", headers=headers(**{"Accept-Language": "en"})).get_data(as_text=True)
    assert "lang=en" not in implicit
    assert "lang=en" in explicit
