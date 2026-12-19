import pytest

from quality.adapters.textpresence import Tests
from tests.unit.support import def_lines, flagged_by

PATH = "tests/test_live.py"
HEAD = (
    "import unittest\nfrom pathlib import Path\n\nimport httpx\n\n\n"
    "def session(path):\n"
    "    return httpx.Client(headers={'Authorization': Path(path).read_text()})\n\n\n"
    "def assert_authenticated(resp):\n"
    "    if resp.status_code == 401:\n"
    "        raise AssertionError('auth')\n\n\n"
    "class LiveTests(unittest.TestCase):\n"
)
REQUESTS = {
    "get with params": "session('keys/api.txt').get('/api/x', params={'a': 1})",
    "get of a url": "session('keys/api.txt').get(f'/api/{self.kind}')",
    "post": "session('keys/api.txt').post('/api/x', json={'a': 1})",
    "put": "session('keys/api.txt').put('/api/x')",
}
LIVE = (
    "    kind = 'x'\n\n"
    "    def test_refused(self):\n"
    "        resp = {request}\n"
    "        assert_authenticated(resp)\n"
    "        self.assertEqual(resp.status_code, 403, resp.text)\n"
)
READ = (
    "    def test_refused(self):\n"
    "        body = Path('keys/api.txt').read_text()\n"
    "        assert_authenticated(body)\n"
    "        self.assertEqual(body, '403', body)\n"
)


def flagged(source: str) -> list:
    return flagged_by(Tests, PATH, {PATH: HEAD + source})


@pytest.mark.parametrize("request_", sorted(REQUESTS))
def test_an_http_request_on_a_session_built_from_a_key_file_is_not_reported(request_):
    assert flagged(LIVE.format(request=REQUESTS[request_])) == []


def test_an_equality_on_a_text_read_from_a_file_is_still_reported():
    assert flagged(READ) == def_lines(HEAD + READ)
