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


def test_a_deleted_report_drops_its_cached_pages_and_keeps_the_others(monkeypatch):
    clocked(monkeypatch, WRITTEN)
    cache = RenderCache(retention_seconds=3600)
    cache.page(("a", 1, "en"), WRITTEN, counted([]))
    cache.page(("a", 1, "de"), WRITTEN, counted([]))
    cache.page(("b", 1, "en"), WRITTEN, counted([]))
    cache.forget("a")
    assert list(cache.pages) == [("b", 1, "en")]
