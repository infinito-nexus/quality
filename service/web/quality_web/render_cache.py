import threading
import time
from collections import OrderedDict

RENDER_CACHE_ENTRIES = 16
PAGE_PART = 4


class RenderCache:
    def __init__(self, retention_seconds, most_bytes):
        """
        Args:
            retention_seconds: The report retention; a cached page goes when its report's own deletion deadline passes.
            most_bytes: Bytes all cached pages may take together; one page may take a PAGE_PART-th of them.
        """
        self.lock = threading.Lock()
        self.pages = OrderedDict()
        self.retention_seconds = retention_seconds
        self.most_bytes = most_bytes
        self.sweep_at = None
        self.timer = None
        self.generation = 0

    def held(self):
        return sum(len(page) for _deadline, page in self.pages.values())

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
        timer = threading.Timer(max(0.0, deadline - time.time()), self.sweep, (self.generation + 1,))
        timer.daemon = True
        timer.start()
        if self.timer is not None:
            self.timer.cancel()
        self.timer, self.sweep_at, self.generation = timer, deadline, self.generation + 1

    def sweep(self, generation):
        """
        Args:
            generation: The schedule() count that started this timer; a
                timer cancelled while it already fired finds a newer count
                and leaves the newer timer alone.
        """
        with self.lock:
            if generation != self.generation:
                return
            self.timer = None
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
            render: Callable that builds the page as the bytes to send; runs only when the key is not cached.

        Returns:
            The page for the key; every call drops the pages whose report is past its deletion deadline, a page past it or above its part of most_bytes is never cached, a timer drops them at the earliest deadline without a request, and the least recently used pages go past RENDER_CACHE_ENTRIES or most_bytes.
        """
        deadline = written + self.retention_seconds
        with self.lock:
            self.expire()
            if key in self.pages:
                self.pages.move_to_end(key)
                return self.pages[key][1]
        page = render()
        with self.lock:
            if time.time() < deadline and len(page) <= self.most_bytes // PAGE_PART:
                self.pages[key] = (deadline, page)
                self.pages.move_to_end(key)
            while len(self.pages) > RENDER_CACHE_ENTRIES or self.held() > self.most_bytes:
                self.pages.popitem(last=False)
            self.schedule()
        return page
