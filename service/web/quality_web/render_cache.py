import threading
import time
from collections import OrderedDict

RENDER_CACHE_ENTRIES = 16


class RenderCache:
    def __init__(self, retention_seconds):
        """
        Args:
            retention_seconds: Age after which a cached page is rendered again; the report retention, so a deleted report is not served on.
        """
        self.lock = threading.Lock()
        self.pages = OrderedDict()
        self.retention_seconds = retention_seconds

    def page(self, key, render):
        """
        Args:
            key: Everything the page depends on: report id, the stored file's stamp, language, language choice, viewer.
            render: Callable that builds the page; runs only when the key is not cached or its page is older than the retention.

        Returns:
            The page for the key; the least recently used page is dropped past RENDER_CACHE_ENTRIES.
        """
        with self.lock:
            if key in self.pages:
                rendered, page = self.pages[key]
                if time.monotonic() - rendered < self.retention_seconds:
                    self.pages.move_to_end(key)
                    return page
                del self.pages[key]
        page = render()
        with self.lock:
            self.pages[key] = (time.monotonic(), page)
            while len(self.pages) > RENDER_CACHE_ENTRIES:
                self.pages.popitem(last=False)
        return page
