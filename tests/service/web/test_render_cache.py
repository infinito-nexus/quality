import pytest
from quality_web import render_cache
from quality_web.render_cache import RenderCache

from tests.service.support import ident
from tests.service.webapp import build, headers, store_report

WRITTEN = 1000.0
MOST_BYTES = 400


def counted(renders):
    def render():
        renders.append(1)
        return b"page"

    return render


def clocked(monkeypatch, now):
    clock = [now]
    monkeypatch.setattr(render_cache.time, "time", lambda: clock[0])
    return clock


def test_cached_report_page_expires_with_its_report_not_with_its_render(monkeypatch):
    now = clocked(monkeypatch, WRITTEN + 3000)
    cache = RenderCache(3600, MOST_BYTES)
    renders = []
    assert cache.page(("a", 1), WRITTEN, counted(renders)) == b"page"
    now[0] = WRITTEN + 3599
    assert cache.page(("a", 1), WRITTEN, counted(renders)) == b"page"
    assert renders == [1]
    now[0] = WRITTEN + 3600
    assert cache.page(("a", 1), WRITTEN, counted(renders)) == b"page"
    assert renders == [1, 1]
    assert list(cache.pages) == []


def test_an_expired_page_leaves_memory_on_a_request_for_another_report(monkeypatch):
    now = clocked(monkeypatch, WRITTEN)
    cache = RenderCache(3600, MOST_BYTES)
    cache.page(("a", 1), WRITTEN, counted([]))
    now[0] = WRITTEN + 3600
    cache.page(("b", 1), WRITTEN + 3600, counted([]))
    assert list(cache.pages) == [("b", 1)]


def faked_timers(monkeypatch) -> list:
    timers = []

    class Timer:
        def __init__(self, delay, action, args):
            self.delay = delay
            self.fire = lambda: action(*args)
            self.cancelled = False
            timers.append(self)

        def start(self):
            pass

        def cancel(self):
            self.cancelled = True

    monkeypatch.setattr(render_cache.threading, "Timer", Timer)
    return timers


def test_an_idle_cache_drops_an_expired_page_at_its_deadline_without_a_request(monkeypatch):
    now = clocked(monkeypatch, WRITTEN)
    timers = faked_timers(monkeypatch)
    cache = RenderCache(3600, MOST_BYTES)
    cache.page(("a", 1), WRITTEN, counted([]))
    cache.page(("b", 1), WRITTEN + 60, counted([]))
    assert [timer.delay for timer in timers] == [3600]
    now[0] = WRITTEN + 3600
    timers[0].fire()
    assert list(cache.pages) == [("b", 1)]
    assert [timer.delay for timer in timers] == [3600, 60]


def test_each_earlier_deadline_cancels_the_timer_it_replaces(monkeypatch):
    clocked(monkeypatch, WRITTEN)
    timers = faked_timers(monkeypatch)
    cache = RenderCache(3600, MOST_BYTES)
    for step in range(5):
        cache.page(("a", step), WRITTEN - step, counted([]))
    assert [timer.delay for timer in timers] == [3600, 3599, 3598, 3597, 3596]
    assert [timer.cancelled for timer in timers] == [True, True, True, True, False]
    timers[0].fire()
    assert cache.timer is timers[-1]
    assert len(cache.pages) == 5


def test_a_timer_that_fails_to_start_leaves_the_running_one_scheduled(monkeypatch):
    clocked(monkeypatch, WRITTEN)
    timers = faked_timers(monkeypatch)
    cache = RenderCache(3600, MOST_BYTES)
    cache.page(("a", 0), WRITTEN, counted([]))

    class Unstartable:
        def __init__(self, *_timer_args):
            self.daemon = False

        def start(self):
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(render_cache.threading, "Timer", Unstartable)
    with pytest.raises(RuntimeError):
        cache.page(("b", 0), WRITTEN - 60, counted([]))
    assert (cache.timer, cache.sweep_at, timers[0].cancelled) == (timers[0], WRITTEN + 3600, False)


def test_a_deleted_report_drops_its_cached_pages_and_keeps_the_others(monkeypatch):
    clocked(monkeypatch, WRITTEN)
    cache = RenderCache(3600, MOST_BYTES)
    cache.page(("a", 1, "en"), WRITTEN, counted([]))
    cache.page(("a", 1, "de"), WRITTEN, counted([]))
    cache.page(("b", 1, "en"), WRITTEN, counted([]))
    cache.forget("a")
    assert list(cache.pages) == [("b", 1, "en")]


def sized(cache, name, size):
    assert cache.page((name,), WRITTEN, lambda: b"x" * size) == b"x" * size
    return [key[0] for key in cache.pages]


def test_the_pages_viewed_longest_ago_go_once_the_bytes_are_used_up(monkeypatch):
    clocked(monkeypatch, WRITTEN)
    cache = RenderCache(3600, MOST_BYTES)
    for name in "abcd":
        sized(cache, name, 100)
    assert sized(cache, "a", 100) == ["b", "c", "d", "a"]
    assert sized(cache, "e", 1) == ["c", "d", "a", "e"]
    assert cache.held() == 301


def test_a_page_above_its_part_of_the_cache_is_rendered_for_each_view(monkeypatch):
    clocked(monkeypatch, WRITTEN)
    cache = RenderCache(3600, MOST_BYTES)
    assert sized(cache, "a", 100) == ["a"]
    assert sized(cache, "b", 101) == ["a"]
    renders = []
    for _view in range(2):
        assert cache.page(("c",), WRITTEN, lambda: renders.append(1) or b"x" * 101) == b"x" * 101
    assert (renders, list(cache.pages)) == ([1, 1], [("a",)])


def test_a_page_two_views_render_at_once_counts_as_viewed_last(monkeypatch):
    clocked(monkeypatch, WRITTEN)
    cache = RenderCache(3600, MOST_BYTES)

    def overtaken():
        for name in "abc":
            sized(cache, name, 100)
        return b"x" * 100

    cache.page(("a",), WRITTEN, overtaken)
    assert sized(cache, "d", 100) == ["b", "c", "a", "d"]


def test_a_report_naming_a_file_outside_utf_8_opens(tmp_path):
    app, state = build(tmp_path)
    store_report(state, 1, unchecked=["src/caf\udce9.py"])
    answer = app.test_client(use_cookies=False).get(f"/r/{ident(1)}", headers=headers())
    assert answer.status_code == 200 and "src/caf\\udce9.py" in answer.get_data(as_text=True)


def test_views_of_large_reports_keep_the_page_cache_within_its_bytes(tmp_path):
    app, state = build(tmp_path)
    settings = app.extensions["quality"]["settings"]
    settings["rate_limits"]["report_views_per_ip_hour"] = 10000
    reason = "x" * (settings["limits"]["report_bytes"] - 1000)
    client = app.test_client(use_cookies=False)
    for number in range(10):
        store_report(state, number, ignored=[{"rule": "r", "paths": [], "reason": reason}])
        answer = client.get(f"/r/{ident(number)}", headers=headers())
        assert answer.status_code == 200 and reason in answer.get_data(as_text=True)
    pages = app.extensions["quality"]["pages"]
    assert 0 < pages.held() <= settings["limits"]["page_cache_bytes"]
