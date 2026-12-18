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
        self.sweep_at = None

    def expire(self):
        now = time.time()
        for key in [key for key, (deadline, _page) in self.pages.items() if now >= deadline]:
            del self.pages[key]

    def schedule(self):
        if not self.pages:
            return
        deadline = min(deadline for deadline, _page in self.pages.values())
        if self.sweep_at is not None and self.sweep_at <= deadline:
            return
        self.sweep_at = deadline
        timer = threading.Timer(max(0.0, deadline - time.time()), self.sweep)
        timer.daemon = True
        timer.start()

    def sweep(self):
        with self.lock:
            self.sweep_at = None
            self.expire()
            self.schedule()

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
            The page for the key; every call drops the pages whose report is past its deletion deadline, a page past it is never cached, a timer drops them at the earliest deadline without a request, and the least recently used page goes past RENDER_CACHE_ENTRIES.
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
            self.schedule()
        return page
