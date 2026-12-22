import pytest
from quality_web import render_cache
from quality_web.render_cache import RenderCache

WRITTEN = 1000.0


def counted(renders):
    def render():
        renders.append(1)
        return "page"

    return render


def clocked(monkeypatch, now):
    clock = [now]
    monkeypatch.setattr(render_cache.time, "time", lambda: clock[0])
    return clock


def test_cached_report_page_expires_with_its_report_not_with_its_render(monkeypatch):
    now = clocked(monkeypatch, WRITTEN + 3000)
    cache = RenderCache(retention_seconds=3600)
    renders = []
    assert cache.page(("a", 1), WRITTEN, counted(renders)) == "page"
    now[0] = WRITTEN + 3599
    assert cache.page(("a", 1), WRITTEN, counted(renders)) == "page"
    assert renders == [1]
    now[0] = WRITTEN + 3600
    assert cache.page(("a", 1), WRITTEN, counted(renders)) == "page"
    assert renders == [1, 1]
    assert list(cache.pages) == []


def test_an_expired_page_leaves_memory_on_a_request_for_another_report(monkeypatch):
    now = clocked(monkeypatch, WRITTEN)
    cache = RenderCache(retention_seconds=3600)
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
    cache = RenderCache(retention_seconds=3600)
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
    cache = RenderCache(retention_seconds=3600)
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
    cache = RenderCache(retention_seconds=3600)
    cache.page(("a", 0), WRITTEN, counted([]))

    class Unstartable:
        def __init__(self, delay, action, args):
            self.daemon = False

        def start(self):
            raise RuntimeError("can't start new thread")

    monkeypatch.setattr(render_cache.threading, "Timer", Unstartable)
    with pytest.raises(RuntimeError):
        cache.page(("b", 0), WRITTEN - 60, counted([]))
    assert (cache.timer, cache.sweep_at, timers[0].cancelled) == (timers[0], WRITTEN + 3600, False)


def test_a_deleted_report_drops_its_cached_pages_and_keeps_the_others(monkeypatch):
    clocked(monkeypatch, WRITTEN)
    cache = RenderCache(retention_seconds=3600)
    cache.page(("a", 1, "en"), WRITTEN, counted([]))
    cache.page(("a", 1, "de"), WRITTEN, counted([]))
    cache.page(("b", 1, "en"), WRITTEN, counted([]))
    cache.forget("a")
    assert list(cache.pages) == [("b", 1, "en")]
