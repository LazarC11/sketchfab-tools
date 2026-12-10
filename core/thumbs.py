"""Disk cache for Sketchfab thumbnails (downloaded in the background)."""

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor

import requests

from core.sketchfab_api import best_thumbnail_url


class ThumbCache:
    def __init__(self, folder, workers=6):
        self.folder = str(folder)
        os.makedirs(self.folder, exist_ok=True)
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.pending = set()

    def path_for(self, model):
        url = best_thumbnail_url(model, max_width=1024)   # 1024x576: sharp on HiDPI / big cards
        if not url:
            return None, None
        h = hashlib.md5(url.encode()).hexdigest()[:10]
        return os.path.join(self.folder, f"{model['uid']}_{h}.jpg"), url

    def get(self, model, on_ready):
        """on_ready(path) is called from a worker thread when the file exists (or right away if cached).
        Returns the path if it's already on disk."""
        path, url = self.path_for(model)
        if not path:
            return None
        if os.path.exists(path):
            return path
        if path in self.pending:
            return None
        self.pending.add(path)

        def job():
            try:
                r = requests.get(url, timeout=(10, 30))
                r.raise_for_status()
                tmp = path + ".part"
                with open(tmp, "wb") as f:
                    f.write(r.content)
                os.replace(tmp, path)
                on_ready(path)
            except Exception:
                pass
            finally:
                self.pending.discard(path)
        self.pool.submit(job)
        return None
