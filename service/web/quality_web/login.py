import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from urllib.parse import urlencode

import requests
from authlib.common.security import generate_token
from authlib.integrations.requests_client import OAuth2Session
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

FLOW_SECONDS = 600
FLOW_KEY_LABEL = b"quality-check login flow"
HTTP_TIMEOUT = 10
DISCOVERY_RETRY_SECONDS = 30
CLOCK_LEEWAY = 30
ID_TOKEN_ALGORITHMS = ["RS256", "ES256", "PS256"]
SWEEP_SECONDS = 60


class DiscoveryUnavailable(RuntimeError):
    pass


class SessionsFull(RuntimeError):
    pass


class Login:
    def __init__(self, settings):
        self.oidc = settings["oidc"]
        self.session_seconds = settings["limits"]["session_hours"] * 3600
        self.sessions_per_subject = settings["limits"]["sessions_per_subject"]
        self.sessions_total = settings["limits"]["sessions_total"]
        self.consumed = {}
        self.swept = 0.0
        self.flow_key = hmac.new(settings["secret"], FLOW_KEY_LABEL, hashlib.sha256).digest()
        self.lock = threading.Lock()
        self.sessions = {}
        self.metadata = None
        self.discovering = threading.Lock()
        self.discovery_failure = None

    @property
    def available(self):
        return self.oidc is not None

    def fetch(self, url):
        response = requests.get(url, timeout=HTTP_TIMEOUT)
        response.raise_for_status()
        return response.json()

    def discovery(self):
        """
        Returns:
            The issuer's metadata, fetched once; at most one thread fetches at a time.

        Raises:
            DiscoveryUnavailable: A fetch is running in another thread, or the last one failed less than DISCOVERY_RETRY_SECONDS ago.
        """
        if self.metadata is not None:
            return self.metadata
        if not self.discovering.acquire(blocking=False):
            raise DiscoveryUnavailable("discovery fetch in progress")
        try:
            failure = self.discovery_failure
            if failure is not None and time.monotonic() < failure:
                raise DiscoveryUnavailable("discovery failed recently")
            try:
                self.metadata = self.fetch(f"{self.oidc['issuer']}/.well-known/openid-configuration")
            except Exception:
                self.discovery_failure = time.monotonic() + DISCOVERY_RETRY_SECONDS
                raise
            return self.metadata
        finally:
            self.discovering.release()

    def client(self):
        return OAuth2Session(
            self.oidc["client_id"],
            redirect_uri=self.oidc["redirect_uri"],
            scope="openid profile",
            code_challenge_method="S256",
            default_timeout=HTTP_TIMEOUT,
        )

    def start(self):
        """
        Returns:
            (signed flow for the short-lived login cookie, authorization URL with state, nonce and S256 challenge).
            The server keeps nothing per started login, so no number of started logins refuses the next one.
        """
        flow = {"state": generate_token(32), "nonce": generate_token(32), "verifier": generate_token(64)}
        endpoint = self.discovery()["authorization_endpoint"]
        url, _state = self.client().create_authorization_url(
            endpoint, state=flow["state"], nonce=flow["nonce"], code_verifier=flow["verifier"]
        )
        payload = base64.urlsafe_b64encode(json.dumps({**flow, "created": time.time()}).encode()).decode()
        return f"{payload}.{self.signature(payload)}", url

    def signature(self, payload):
        return hmac.new(self.flow_key, payload.encode(), hashlib.sha256).hexdigest()

    def unseal(self, sealed):
        """
        Args:
            sealed: Value of the login cookie, or None.

        Returns:
            The flow start() signed, or None when the value is missing, forged or older than FLOW_SECONDS.
        """
        payload, _dot, signature = (sealed or "").partition(".")
        if not hmac.compare_digest(signature.encode(), self.signature(payload).encode()):
            return None
        flow = json.loads(base64.urlsafe_b64decode(payload))
        return flow if flow["created"] > time.time() - FLOW_SECONDS else None

    def finish(self, sealed, state, code, replaced):
        """
        Args:
            sealed: Value of the login cookie, or None.
            state: State parameter of the callback, or None.
            code: Authorization code of the callback, or None.
            replaced: Value of the session cookie, or None; that session ends with the sign-in.

        Returns:
            A new session token, or None when the flow, the state or the ID token does not check out, or when the flow was already used.

        Raises:
            SessionsFull: The service holds sessions_total live sessions.
        """
        flow = self.unseal(sealed)
        if flow is None or not self.consume(flow):
            return None
        if not state or not code or not secrets.compare_digest(state, flow["state"]):
            return None
        endpoint = self.discovery()["token_endpoint"]
        token = self.client().fetch_token(endpoint, code=code, code_verifier=flow["verifier"])
        record = self.record(self.claims(token.get("id_token"), flow["nonce"]))
        if record is None:
            return None
        session = secrets.token_urlsafe(32)
        self.admit(session, record, replaced)
        return session

    def record(self, claims):
        """
        Args:
            claims: Validated ID token claims, or None.

        Returns:
            name, subject and member of the new session, or None when a name claim is missing.
        """
        if claims is None or not all(isinstance(claims.get(key), str) for key in ("sub", "preferred_username")):
            return None
        groups = claims.get(self.oidc["group_claim"]) or []
        member = isinstance(groups, list) and self.oidc["member_group"] in groups
        return {"name": claims["preferred_username"], "subject": claims["sub"], "member": member}

    def consume(self, flow):
        """
        Args:
            flow: A flow unseal() returned.

        Returns:
            True for the first callback that presents the flow, success or failure; False for every later one.
        """
        now = time.time()
        with self.lock:
            self.consumed = {state: expires for state, expires in self.consumed.items() if expires > now}
            if flow["state"] in self.consumed:
                return False
            self.consumed[flow["state"]] = flow["created"] + FLOW_SECONDS
        return True

    def admit(self, token, record, replaced):
        """
        Args:
            token: The new session token.
            record: name, subject and member of the new session.
            replaced: The session token whose place the new one takes, or None.

        Raises:
            SessionsFull: sessions_total live sessions remain after the subject's oldest sessions beyond sessions_per_subject - 1 are evicted.
        """
        now = time.time()
        with self.lock:
            self.expire(now)
            self.sessions.pop(replaced, None)
            own = [key for key, session in self.sessions.items() if session["subject"] == record["subject"]]
            for key in own[: max(0, len(own) - self.sessions_per_subject + 1)]:
                del self.sessions[key]
            if len(self.sessions) >= self.sessions_total:
                raise SessionsFull("session table is full")
            self.sessions[token] = {**record, "created": now}

    def expire(self, now):
        """
        Args:
            now: Epoch seconds; the caller holds self.lock.
        """
        cutoff = now - self.session_seconds
        self.sessions = {token: session for token, session in self.sessions.items() if session["created"] >= cutoff}

    def claims(self, id_token, nonce):
        if not isinstance(id_token, str):
            return None
        registry = jwt.JWTClaimsRegistry(
            leeway=CLOCK_LEEWAY,
            iss={"essential": True, "value": self.oidc["issuer"]},
            aud={"essential": True, "value": self.oidc["client_id"]},
            nonce={"essential": True, "value": nonce},
            exp={"essential": True},
        )
        try:
            keys = KeySet.import_key_set(self.fetch(self.discovery()["jwks_uri"]))
            token = jwt.decode(id_token, keys, algorithms=ID_TOKEN_ALGORITHMS)
            registry.validate(token.claims)
        except (JoseError, ValueError, TypeError):
            return None
        return token.claims

    def sweep(self):
        now = time.time()
        with self.lock:
            if now - self.swept < SWEEP_SECONDS:
                return
            self.swept = now
            self.expire(now)

    def identity(self, token):
        """
        Args:
            token: Value of the session cookie, or None.

        Returns:
            {"name", "subject", "member"} of a live session, subject being the ID token's sub claim, or None.
        """
        with self.lock:
            session = self.sessions.get(token or "")
            if session is not None and session["created"] < time.time() - self.session_seconds:
                del self.sessions[token]
                session = None
        return None if session is None else {key: session[key] for key in ("name", "subject", "member")}

    def logout(self, token):
        """
        Args:
            token: Value of the session cookie, or None.

        Returns:
            The IdP's end-session URL, known from the configuration, so a logout fetches nothing, right after a restart either.
        """
        with self.lock:
            self.sessions.pop(token or "", None)
        query = urlencode({"client_id": self.oidc["client_id"], "post_logout_redirect_uri": self.oidc["logout_redirect"]})
        return f"{self.oidc['end_session_endpoint']}?{query}"
