from quality_web import render_cache
from quality_web.render_cache import RenderCache


def counted(renders):
    def render():
        renders.append(1)
        return "page"

    return render


def clocked(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(render_cache.time, "monotonic", lambda: now[0])
    return now


def test_cached_report_page_expires_with_the_retention_period(monkeypatch):
    now = clocked(monkeypatch)
    cache = RenderCache(retention_seconds=3600)
    renders = []
    assert cache.page(("a", 1), counted(renders)) == "page"
    now[0] += 3599
    assert cache.page(("a", 1), counted(renders)) == "page"
    assert renders == [1]
    now[0] += 2
    assert cache.page(("a", 1), counted(renders)) == "page"
    assert renders == [1, 1]


def test_an_expired_page_leaves_memory_on_a_request_for_another_report(monkeypatch):
    now = clocked(monkeypatch)
    cache = RenderCache(retention_seconds=3600)
    cache.page(("a", 1), counted([]))
    now[0] += 3600
    cache.page(("b", 1), counted([]))
    assert list(cache.pages) == [("b", 1)]


def test_a_deleted_report_drops_its_cached_pages_and_keeps_the_others(monkeypatch):
    clocked(monkeypatch)
    cache = RenderCache(retention_seconds=3600)
    cache.page(("a", 1, "en"), counted([]))
    cache.page(("a", 1, "de"), counted([]))
    cache.page(("b", 1, "en"), counted([]))
    cache.forget("a")
    assert list(cache.pages) == [("b", 1, "en")]
