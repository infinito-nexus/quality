import json
import time

import pytest
from altcha import Challenge, Payload, Solution, create_challenge, solve_challenge

from tests.service.web.test_web import challenge_of, limits
from tests.service.webapp import (
    build,
    headers,
    login,
    queued,
    session_cookie,
    solve,
    text_job,
)


def unsolved(challenge_json: str) -> str:
    challenge = Challenge.from_dict(json.loads(challenge_json))
    solution = solve_challenge(challenge)
    return Payload(challenge, Solution(solution.counter + 1, solution.derived_key)).to_base64()


def self_signed(challenge_json: str) -> str:
    issued = Challenge.from_dict(json.loads(challenge_json)).parameters
    forged = create_challenge(issued.algorithm, issued.cost, expires_at=int(time.time()) + 60, hmac_secret="0" * 64)
    return solve(json.dumps(forged.to_dict()))


@pytest.mark.parametrize("answer", [unsolved, self_signed])
def test_only_a_solved_challenge_of_this_service_creates_a_job(tmp_path, answer):
    app, state = build(tmp_path)
    client = app.test_client(use_cookies=False)
    refused = client.post("/submit", data=text_job(altcha=answer(challenge_of(client))), headers=headers())
    assert (refused.status_code, queued(state)) == (403, [])
    solved = client.post("/submit", data=text_job(altcha=solve(challenge_of(client))), headers=headers())
    assert (solved.status_code, len(queued(state))) == (303, 1)


def test_a_member_is_served_past_every_queue_and_rate_limit(tmp_path):
    app, state = build(tmp_path, **limits(anonymous_per_ip_hour=1, anonymous_hourly_total=1, per_host_hour=1, registered_per_user_hour=1))
    app.extensions["quality"]["settings"]["limits"].update(anonymous_queue=1, registered_queue=1)
    client = app.test_client(use_cookies=False)
    job = {"kind": "url", "url": "https://example.org/a/b"}

    def codes(cookie) -> list:
        return [client.post("/account/submit", data=job, headers=headers(**cookie)).status_code for _ in range(3)]

    assert codes(session_cookie(login(app, name="bob"))) == [303, 429, 429]
    assert codes(session_cookie(login(app, member=True))) == [303, 303, 303]
    assert [name[0] for name in queued(state)] == ["0", "0", "0", "1"]
