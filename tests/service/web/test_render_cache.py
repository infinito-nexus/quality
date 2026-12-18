from quality_web import render_cache
from quality_web.render_cache import RenderCache


def counted(renders):
    def render():
        renders.append(1)
        return "page"

    return render


def test_cached_report_page_expires_with_the_retention_period(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(render_cache.time, "monotonic", lambda: now[0])
    cache = RenderCache(retention_seconds=3600)
    renders = []
    assert cache.page("k", counted(renders)) == "page"
    now[0] += 3599
    assert cache.page("k", counted(renders)) == "page"
    assert renders == [1]
    now[0] += 2
    assert cache.page("k", counted(renders)) == "page"
    assert renders == [1, 1]
