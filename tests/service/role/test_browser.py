import json
import subprocess
from pathlib import Path

import pytest

from tests.service.support import ROLE

POLICY = ROLE / "tests" / "e2e" / "playwright" / "csp-policy.js"
ASKED = Path(__file__).with_name("foreign.js")
BASE = "https://quality.example"
CDN = "https://cdn.example"
CONSENT = f"{CDN}/_shared/js/consent.js"


@pytest.mark.needs("node")
def test_a_page_asks_only_its_service_and_the_consent_script_of_core():
    foreign = [
        f"{CDN}/_shared/js/other.js",
        f"{CONSENT}.map",
        f"{CONSENT}?user=1",
        f"{CDN}.evil.example/_shared/js/consent.js",
        "https://other.example/_shared/js/consent.js",
        f"{BASE}.evil.example/",
    ]
    command = ["node", ASKED, POLICY, BASE, CDN, f"{BASE}/", f"{BASE}/static/app.js", CONSENT, *foreign]
    assert json.loads(subprocess.run(command, capture_output=True, text=True, timeout=60, check=True).stdout) == foreign
