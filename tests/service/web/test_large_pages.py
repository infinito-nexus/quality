import re
import subprocess
import sys
import tracemalloc

import pytest
import yaml

from tests.service.support import ROLE, ROOT, ident, image_settings
from tests.service.webapp import BASE, build, headers, store_report

PAGES_AT_ONCE = BASE["limits"]["report_renders"]
ENTRIES = BASE["limits"]["report_entries"]
MIB = 1 << 20
FULL = BASE["limits"]["report_bytes"] - 5000

THREADS = """
import ctypes, threading
together = threading.Barrier(8)
def work():
    together.wait()
    held = [bytes(2000) for _ in range(1000)]
    together.wait()
threads = [threading.Thread(target=work) for _ in range(8)]
for thread in threads: thread.start()
for thread in threads: thread.join()
libc = ctypes.CDLL(None)
libc.fopen.restype = ctypes.c_void_p
out = ctypes.c_void_p(libc.fopen(b"/dev/stdout", b"w"))
libc.malloc_info(0, out)
libc.fflush(out)
"""


def share():
    """
    Returns:
        Bytes one page may take while it is built: all pages built at once take at most half of the web app's container.
    """
    limit = yaml.safe_load((ROLE / "meta" / "services.yml").read_text(encoding="utf-8"))["quality-check"]["mem_limit"]
    assert limit.endswith("g")
    return float(limit.removesuffix("g")) * 1024 * MIB / 2 / PAGES_AT_ONCE


def texts(number, beside):
    """
    Args:
        number: How many texts fill the report together.
        beside: Bytes JSON takes for one of them beside its apostrophes.

    Returns:
        That many different texts which together fill a report, each with characters HTML writes longer and one outside the basic plane.
    """
    return [f"{index}\U0001f600" + "'" * (FULL // number - beside) for index in range(number)]


def exclusion(paths, reason):
    return {"rule": "coding.unused-import", "paths": paths, "reason": reason}


def view(tmp_path, lists):
    """
    Returns:
        (answer of the app for a stored report with these lists, most bytes of memory it took).
    """
    app, state = build(tmp_path)
    assert len(store_report(state, 1, findings=[], **lists)) <= BASE["limits"]["report_bytes"]
    client = app.test_client(use_cookies=False)
    tracemalloc.start()
    try:
        answer = client.get(f"/r/{ident(1)}", headers=headers())
        return answer, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize(
    "lists",
    [
        {"ignored": [exclusion(texts(4300, 22), "generated")]},
        {"ignored": [exclusion(texts(ENTRIES - 1, 22), "generated")]},
        {"ignored": [exclusion([], reason) for reason in texts(4300, 82)]},
        {"parse_incomplete": texts(ENTRIES, 22)},
    ],
    ids=["long patterns", "many patterns", "long reasons", "many paths"],
)
def test_the_page_of_a_report_at_its_limits_is_built_within_its_share_of_memory(tmp_path, lists):
    answer, peak = view(tmp_path, lists)
    assert answer.status_code == 200 and answer.content_length > FULL
    assert peak <= share(), f"{peak / MIB:.0f} MiB for a page of {answer.content_length / MIB:.0f} MiB"


def test_an_exclusion_with_many_patterns_shows_each_of_them_a_hundred_to_a_paragraph(tmp_path):
    patterns = [f"generated/{number:03}/**" for number in range(250)]
    answer, _peak = view(tmp_path, {"ignored": [exclusion([*patterns, ""], "made by a tool"), exclusion([], "legacy")]})
    text = answer.get_data(as_text=True)
    many, whole = [line for line in text.split("<li>") if "coding.unused-import" in line]
    shown = [re.findall(r"generated/\d+/\*\*", paragraph) for paragraph in many.split("<p>")]
    assert [len(found) for found in shown] == [100, 100, 50]
    assert sum(shown, []) == patterns
    assert (text.count("made by a tool"), "whole project" in many, "whole project" in whole) == (1, False, True)


def test_the_threads_of_the_web_app_take_their_memory_from_one_arena():
    stage = (ROOT / "service" / "web" / "Dockerfile").read_text(encoding="utf-8").rpartition("\nFROM ")[2]
    done = subprocess.run([sys.executable, "-c", THREADS], env=image_settings(stage), capture_output=True, text=True, check=True)
    assert done.stdout.count("<heap nr=") == 1
