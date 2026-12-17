import threading
from collections import OrderedDict

RENDER_CACHE_ENTRIES = 16


class RenderCache:
    def __init__(self):
        self.lock = threading.Lock()
        self.pages = OrderedDict()

    def page(self, key, render):
        """
        Args:
            key: Everything the page depends on: report id, the stored file's stamp, language, viewer.
            render: Callable that builds the page; runs only when the key is not cached.

        Returns:
            The page for the key; the least recently used page is dropped past RENDER_CACHE_ENTRIES.
        """
        with self.lock:
            if key in self.pages:
                self.pages.move_to_end(key)
                return self.pages[key]
        page = render()
        with self.lock:
            self.pages[key] = page
            while len(self.pages) > RENDER_CACHE_ENTRIES:
                self.pages.popitem(last=False)
        return page
