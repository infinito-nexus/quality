import base64
import io
import json
import time
from importlib.metadata import version
from urllib.parse import urlsplit

import launcher
from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    make_response,
    redirect,
    render_template,
    request,
    stream_template,
    url_for,
)

from quality_web import i18n
from quality_web.access import principal, site
from quality_web.login import SessionsFull
from quality_web.spool import SpoolFull

SESSION_COOKIE = "__Host-quality-session"
LOGIN_COOKIE = "__Host-quality-login"
LOGIN_COOKIE_SECONDS = 600
NOT_COVERED = "not_covered: "
LEGAL_LANGUAGES = ("en", "de")
LEGAL_CONTEXT = ("controller", "limits", "resolvers", "host_log_days")
TOOL_OFF = "not_covered: tool "
PARSE_GAP = "parse incomplete: "
SKIPPED = "unchecked: "
VIEW_BYTES = 65536
PATHS_PER_LINE = 100

pages = Blueprint("pages", __name__)
pages.url_defaults(i18n.keep_language)


def quality():
    return current_app.extensions["quality"]


def current_user():
    return quality()["login"].identity(request.cookies.get(SESSION_COOKIE))


@pages.before_app_request
def sweep_memory():
    quality()["login"].sweep()
    quality()["limiter"].sweep()


@pages.app_context_processor
def page_context():
    return {"user": current_user(), "login_available": quality()["login"].available}


@pages.app_template_filter("uncovered_rules")
def uncovered_rules(notes):
    """
    Args:
        notes: The notes of a finished scan.

    Returns:
        (rule, reason) per rule a not_covered note names, such as one whose unbundled tool is not on PATH; the
        tools the repository switched off stay with the exclusions.
    """
    found = [note.removeprefix(NOT_COVERED) for note in notes if note.startswith(NOT_COVERED) and not note.startswith(TOOL_OFF)]
    return [note.partition(": ")[::2] for note in found]


@pages.app_template_filter("day")
def day(seconds):
    """
    Args:
        seconds: When a scan finished, in seconds since 1970.

    Returns:
        Its day in UTC, which every language of the page can read.
    """
    return time.strftime("%Y-%m-%d", time.gmtime(seconds))


def form_context(tier):
    settings = quality()["settings"]
    captcha = tier == "anonymous" and settings["access"]["captcha"]
    endpoint = "pages.submit_anonymous" if tier == "anonymous" else "pages.submit_account"
    return {
        "action": url_for(endpoint),
        "challenge": quality()["captcha"].challenge() if captcha else None,
        "languages": sorted(launcher.LANGUAGES),
        "upload_bytes": settings["limits"]["upload_bytes"],
    }


@pages.get("/healthz")
def health():
    return "ok"


@pages.get("/")
def index():
    anonymous = quality()["settings"]["access"]["anonymous"]
    return render_template("index.html.j2", form=form_context("anonymous") if anonymous else None)


@pages.get("/account/")
def account():
    user = current_user()
    if user is None:
        return redirect(url_for("pages.login"))
    return render_template("index.html.j2", form=form_context("member" if user["member"] else "registered"))


def require_origin():
    expected = quality()["settings"]["public_url"].rstrip("/")
    origin = request.headers.get("Origin", "").rstrip("/")
    if origin == expected:
        return
    if origin == "null" and request.headers.get("Sec-Fetch-Site") == "same-origin":
        return
    abort(403)


def content_job(job, data):
    if len(data) > quality()["settings"]["limits"]["upload_bytes"]:
        abort(413)
    if not data:
        abort(400)
    return {**job, "content": base64.b64encode(data).decode("ascii")}


def read_job():
    kind = request.form.get("kind")
    if kind == "url":
        url = request.form.get("url", "").strip()
        if not launcher.valid_url(url):
            abort(400)
        return {"kind": "url", "url": url}
    if kind == "text":
        language = request.form.get("language")
        if language not in launcher.LANGUAGES:
            abort(400)
        return content_job({"kind": "text", "language": language}, request.form.get("text", "").encode())
    upload = request.files.get("file")
    if kind != "file" or upload is None:
        abort(400)
    data = upload.stream.read(quality()["settings"]["limits"]["upload_bytes"] + 1)
    return content_job({"kind": "file", "name": launcher.safe_name(upload.filename or "")}, data)


def enqueue(tier, job, kind, identity):
    try:
        job_id = quality()["spool"].submit(tier, job, principal(quality()["settings"]["secret"], kind, identity))
    except SpoolFull:
        abort(429)
    return redirect(url_for("pages.report", job_id=job_id), code=303)


@pages.post("/submit")
def submit_anonymous():
    settings = quality()["settings"]
    require_origin()
    if not settings["access"]["anonymous"]:
        abort(403)
    if settings["access"]["captcha"] and not quality()["captcha"].verify(request.form.get("altcha")):
        abort(403)
    job = read_job()
    if quality()["spool"].queued("anonymous") >= settings["limits"]["anonymous_queue"]:
        abort(429)
    limits = settings["rate_limits"]
    checks = [
        ("address", request.environ["quality.address"], limits["anonymous_per_ip_hour"]),
        ("total", "anonymous", limits["anonymous_hourly_total"]),
    ]
    if job["kind"] == "url":
        checks.append(("host", urlsplit(job["url"]).hostname, limits["per_host_hour"]))
    if not quality()["limiter"].allow(checks):
        abort(429)
    return enqueue("anonymous", job, "address", site(request.environ["quality.address"]))


@pages.post("/account/submit")
def submit_account():
    require_origin()
    user = current_user()
    if user is None:
        abort(403)
    job = read_job()
    if user["member"]:
        return enqueue("member", job, "account", user["subject"])
    settings = quality()["settings"]
    if quality()["spool"].queued("registered") >= settings["limits"]["registered_queue"]:
        abort(429)
    limit = settings["rate_limits"]["registered_per_user_hour"]
    if not quality()["limiter"].allow([("user", user["subject"], limit)]):
        abort(429)
    return enqueue("registered", job, "account", user["subject"])


def tagged(notes, prefix):
    return [note.removeprefix(prefix) for note in notes if note.startswith(prefix)]


def coverage(document):
    """
    Args:
        document: A stored report.

    Returns:
        The template values read from the scan's tool notes: switched_off as (tool, reason) per tool the scanned
        repository's .quality/scanning.yml switched off, parse_incomplete as the paths a tool read only in part
        (joined with the report's own list), skipped as "path: reason" of the files a tool skipped.
    """
    if document["status"] != "done":
        return {"switched_off": [], "parse_incomplete": [], "skipped": []}
    result = document["result"]
    return {
        "switched_off": [note.partition(": ")[::2] for note in tagged(result["notes"], TOOL_OFF)],
        "parse_incomplete": sorted({*result["parse_incomplete"], *tagged(result["notes"], PARSE_GAP)}),
        "skipped": tagged(result["notes"], SKIPPED),
    }


def count_report_view(size):
    """
    Args:
        size: Bytes of the stored report; every full VIEW_BYTES of it counts as one more view.
    """
    limit = quality()["settings"]["rate_limits"]["report_views_per_ip_hour"]
    cost = 1 + size // VIEW_BYTES
    if not quality()["limiter"].allow_cost([("report", site(request.environ["quality.address"]), limit)], cost):
        abort(429)


@pages.get("/r/<job_id>")
def report(job_id):
    renders = quality()["renders"]
    if not renders.acquire(blocking=False):
        abort(429)
    try:
        return show_report(quality()["spool"], job_id)
    finally:
        renders.release()


def show_report(spool, job_id):
    """
    Args:
        spool: The app's Spool.
        job_id: Id from the report link.

    Returns:
        The report or pending page; runs only while the caller holds one of the limits.report_renders slots. A report
        older than limits.retention_hours is gone, though its file stays until the launcher runs again.
    """
    if outlived(spool.stamp(job_id)):
        quality()["pages"].forget(job_id)
        abort(404)
    size = spool.stored(job_id)
    if size is not None:
        count_report_view(size)
    stamp = spool.stamp(job_id)
    if size is None and stamp is not None:
        size = stamp[2]
        count_report_view(size)
    if stamp is None:
        quality()["pages"].forget(job_id)
        return build_page(spool, job_id, size)
    key = (job_id, stamp, g.language, g.explicit, json.dumps(current_user(), sort_keys=True))
    return quality()["pages"].page(key, stamp[1] / 1e9, lambda: build_page(spool, job_id, size))


def outlived(stamp):
    hours = quality()["settings"]["limits"]["retention_hours"]
    return stamp is not None and stamp[1] / 1e9 < time.time() - hours * 3600


def build_page(spool, job_id, size):
    state, document = spool.status(job_id)
    if state is None:
        abort(404)
    if state != "report":
        return encoded("pending.html.j2", state=state)
    if size is None:
        count_report_view(len(json.dumps(document)))
    hours = quality()["settings"]["limits"]["retention_hours"]
    return encoded("report.html.j2", report=document, hours=hours, paths_per_line=PATHS_PER_LINE, **coverage(document))


def encoded(template, **context):
    """
    Args:
        template: Name of the template.
        context: Its variables.

    Returns:
        The page as the bytes to send, encoded piece by piece, so the page never stands in memory as text; a file name
        outside UTF-8 shows its byte as an escape.
    """
    page = io.BytesIO()
    for piece in stream_template(template, **context):
        page.write(piece.encode("utf-8", "backslashreplace"))
    return page.getvalue()


@pages.get("/<any(privacy, terms):page>")
def legal(page):
    interface = g.language
    language = next(code for code in (request.args.get("lang"), interface, i18n.DEFAULT) if code in LEGAL_LANGUAGES)
    settings = quality()["settings"]
    return render_template(
        "legal.html.j2",
        body=f"legal/{language}/{page}.html",
        body_language=language,
        english_only=language == i18n.DEFAULT and interface != i18n.DEFAULT,
        **{key: settings[key] for key in LEGAL_CONTEXT},
    )


@pages.get("/notices")
def notices():
    return render_template("notices.html.j2", version=version)


def require_login():
    if not quality()["login"].available:
        abort(404)


def refuse_embedded():
    """
    Raises:
        HTTPException: 403 when the browser says that an image, a frame or a script asks. A foreign page could use up a
            person's hourly limit that way.
    """
    if request.headers.get("Sec-Fetch-Dest") not in (None, "document"):
        abort(403)


def within_hourly_limit(kind):
    """
    Args:
        kind: "login" or "logout"; each has a limit and a count of its own.

    Returns:
        True and counts the request when the client address is within its limit, else False.
    """
    limit = quality()["settings"]["rate_limits"][f"{kind}_per_ip_hour"]
    return quality()["limiter"].allow([(kind, request.environ["quality.address"], limit)])


@pages.get("/account/login")
def login():
    require_login()
    refuse_embedded()
    if not within_hourly_limit("login"):
        abort(429)
    flow_id, url = quality()["login"].start()
    response = redirect(url)
    response.set_cookie(
        LOGIN_COOKIE, flow_id, max_age=LOGIN_COOKIE_SECONDS, secure=True, httponly=True, samesite="Lax", path="/"
    )
    return response


@pages.get("/account/callback")
def callback():
    if not quality()["login"].available:
        abort(404)
    flow_id, replaced = request.cookies.get(LOGIN_COOKIE), request.cookies.get(SESSION_COOKIE)
    try:
        token = quality()["login"].finish(flow_id, request.args.get("state"), request.args.get("code"), replaced)
    except SessionsFull:
        abort(503)
    if token is None:
        abort(403)
    response = redirect(url_for("pages.account"))
    response.delete_cookie(LOGIN_COOKIE, path="/", secure=True, httponly=True, samesite="Lax")
    seconds = quality()["settings"]["limits"]["session_hours"] * 3600
    response.set_cookie(SESSION_COOKIE, token, max_age=seconds, secure=True, httponly=True, samesite="Lax", path="/")
    return response


@pages.get("/account/logout")
def logout():
    require_login()
    refuse_embedded()
    signed_in = current_user() is not None
    response = redirect(quality()["login"].logout(request.cookies.get(SESSION_COOKIE)))
    if not signed_in and not within_hourly_limit("logout"):
        response = make_response(render_template("message.html.j2", key="logout.limited"), 429)
    response.delete_cookie(SESSION_COOKIE, path="/", secure=True, httponly=True, samesite="Lax")
    return response
