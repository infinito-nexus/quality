import copy
import json
import time
from pathlib import Path

from altcha import Challenge, Payload, solve_challenge
from quality_web import create_app

from tests.service.support import REPORT, ROLE, ROOT, ident

ORIGIN = "https://quality.example"
SECRET = "s" * 64
BASE = json.loads((ROOT / "service" / "dev" / "config.json").read_text(encoding="utf-8"))
OIDC = {
    "issuer": "https://login.example/realms/main",
    "client_id": "quality-check",
    "redirect_uri": f"{ORIGIN}/account/callback",
    "end_session_endpoint": "https://login.example/realms/main/protocol/openid-connect/logout",
    "logout_redirect": f"{ORIGIN}/",
    "group_claim": "groups",
    "member_group": "/roles/web-app-cst-quality-check/member",
}


def build(tmp_path: Path, **changes):
    """
    Args:
        tmp_path: Directory for the state, the secret and the configuration.
        changes: Top-level configuration keys to replace, such as access or rate_limits.

    Returns:
        (Flask app, state directory).
    """
    state = tmp_path / "state"
    for name in ("spool", "reports", "claimed"):
        (state / name).mkdir(parents=True, exist_ok=True)
    secret = tmp_path / "secret"
    secret.write_text(SECRET, encoding="utf-8")
    settings = copy.deepcopy(BASE)
    settings.update(
        state_dir=str(state), legal_dir=str(ROLE / "files" / "legal"), secret_file=str(secret), public_url=ORIGIN
    )
    settings["limits"]["captcha_cost"] = 10
    settings["oidc"] = OIDC
    settings.update(copy.deepcopy(changes))
    config = tmp_path / "config.json"
    config.write_text(json.dumps(settings), encoding="utf-8")
    return create_app(str(config)), state


def solve(challenge_json: str) -> str:
    challenge = Challenge.from_dict(json.loads(challenge_json))
    solution = solve_challenge(challenge)
    return Payload(challenge, solution).to_base64()


def headers(address="203.0.113.7", **extra):  # nocheck: clean.default-value -- the documentation address a request comes from unless a test varies it
    """
    Args:
        address: X-Real-IP of the client; by default a TEST-NET-3 address (RFC 5737) that no real client has.
        extra: Further headers.
    """
    return {"X-Real-IP": address, "Origin": ORIGIN, **extra}


def text_job(**extra):
    return {"kind": "text", "language": "python", "text": "import os\n", **extra}


def queued(state: Path) -> list:
    return sorted(path.name for path in (state / "spool").iterdir() if not path.name.startswith("."))


def login(app, name="alice", member=False, created=None) -> str:  # nocheck: clean.default-value -- the account a web test logs in as unless it varies the name
    """
    Args:
        app: Flask app whose login service holds the session.
        name: User name; "alice" by default, since only tests comparing two users need a second name. The session's
            subject derives from it.
        member: Whether the user holds the member group.
        created: Session start in epoch seconds; None means now.

    Returns:
        The session token.
    """
    login_service = app.extensions["quality"]["login"]
    token = f"token-{name}"
    session = {"name": name, "subject": f"subject-{name}", "member": member}
    login_service.sessions[token] = {**session, "created": created or time.time()}
    return token


def session_cookie(token: str) -> dict:
    return {"Cookie": f"__Host-quality-session={token}"}


def store_report(state: Path, number: int, **lists) -> str:
    """
    Args:
        state: State directory of the app.
        number: Job number, turned into its 32-digit id.
        lists: Fields of the scan's result that differ from the sample report.

    Returns:
        The report of a finished scan as the launcher stored it.
    """
    document = {"status": "done", "reason": None, "kind": "url", "commit": None, "history": None, "quality": "local", "database": None, "finished": 0}
    stored = json.dumps({**document, "result": {**REPORT, **lists}})
    (state / "reports" / f"{ident(number)}.json").write_text(stored, encoding="utf-8")
    return stored


def report_page(tmp_path: Path, number: int) -> str:
    """
    Args:
        tmp_path: Directory whose state/ holds the report.
        number: Job number, turned into its 32-digit id.

    Returns:
        The report page as an anonymous visitor gets it.
    """
    app, _state = build(tmp_path)
    return app.test_client(use_cookies=False).get(f"/r/{ident(number)}", headers=headers()).get_data(as_text=True)
