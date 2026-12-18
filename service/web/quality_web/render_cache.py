import threading
import time
from collections import OrderedDict

RENDER_CACHE_ENTRIES = 16


class RenderCache:
    def __init__(self, retention_seconds):
        """
        Args:
            retention_seconds: The report retention; a cached page goes when its report's own deletion deadline passes.
        """
        self.lock = threading.Lock()
        self.pages = OrderedDict()
        self.retention_seconds = retention_seconds

    def expire(self):
        now = time.time()
        for key in [key for key, (deadline, _page) in self.pages.items() if now >= deadline]:
            del self.pages[key]

    def forget(self, job_id):
        """
        Args:
            job_id: Report whose cached pages are dropped, the first item of their keys.
        """
        with self.lock:
            for key in [key for key in self.pages if key[0] == job_id]:
                del self.pages[key]

    def page(self, key, written, render):
        """
        Args:
            key: Everything the page depends on, the report id first: report id, the stored file's stamp, language, language choice, viewer.
            written: Modification time of the stored report in seconds since the epoch, from which the launcher counts its retention.
            render: Callable that builds the page; runs only when the key is not cached.

        Returns:
            The page for the key; every call drops the pages whose report is past its deletion deadline, a page past it is never cached, and the least recently used page goes past RENDER_CACHE_ENTRIES.
        """
        deadline = written + self.retention_seconds
        with self.lock:
            self.expire()
            if key in self.pages:
                self.pages.move_to_end(key)
                return self.pages[key][1]
        page = render()
        with self.lock:
            if time.time() < deadline:
                self.pages[key] = (deadline, page)
            while len(self.pages) > RENDER_CACHE_ENTRIES:
                self.pages.popitem(last=False)
        return page
