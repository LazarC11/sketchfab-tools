"""Keeps track of uploads/reuploads: packing -> uploading (with %) -> Sketchfab processing -> done/failed.

Processing is polled in the background, so the app stays usable while Sketchfab works."""

import threading
import time
from collections import OrderedDict

from core.sketchfab_api import SketchfabClient

ACTIVE = ("queued", "packing", "uploading", "processing")
POLL_SECONDS = 4
GIVE_UP_AFTER = 90 * 60


class Tracker:
    def __init__(self, on_change):
        self.on_change = on_change          # called (from any thread) with the entry id
        self.entries = OrderedDict()
        self.lock = threading.Lock()
        self._n = 0
        threading.Thread(target=self._poll_loop, daemon=True).start()

    # ---------------------------------------------------------- entries
    def new(self, kind, name, token, uid=None):
        with self.lock:
            self._n += 1
            eid = self._n
            self.entries[eid] = {"id": eid, "kind": kind, "name": name, "uid": uid, "token": token,
                                 "phase": "queued", "pct": 0.0, "sent": 0, "total": 0, "state": "",
                                 "error": "", "started": time.time(), "ended": None, "detail": None}
        self.on_change(eid)
        return eid

    def update(self, eid, **kw):
        with self.lock:
            e = self.entries.get(eid)
            if not e:
                return
            e.update(kw)
            if kw.get("phase") in ("done", "failed", "cancelled") and not e["ended"]:
                e["ended"] = time.time()
        self.on_change(eid)

    def upload_progress(self, eid):
        def cb(sent, total):
            self.update(eid, phase="uploading", sent=sent, total=total, pct=(sent / total) if total else 0)
        return cb

    def watch(self, eid, uid):
        """Upload finished - now follow Sketchfab's processing."""
        self.update(eid, uid=uid, phase="processing", pct=1.0, state="PENDING", processing_since=time.time())

    def get(self, eid):
        with self.lock:
            e = self.entries.get(eid)
            return dict(e) if e else None

    def all(self):
        with self.lock:
            return [dict(e) for e in self.entries.values()]

    def active_count(self):
        with self.lock:
            return sum(1 for e in self.entries.values() if e["phase"] in ACTIVE)

    def active_for(self, uid):
        """Latest still-running entry for a model, or None."""
        with self.lock:
            for e in reversed(self.entries.values()):
                if e["uid"] == uid and e["phase"] in ACTIVE:
                    return dict(e)
        return None

    def clear_finished(self):
        with self.lock:
            for k in [k for k, e in self.entries.items() if e["phase"] not in ACTIVE]:
                del self.entries[k]
        self.on_change(None)

    # ---------------------------------------------------------- polling
    def _poll_loop(self):
        while True:
            time.sleep(POLL_SECONDS)
            with self.lock:
                todo = [dict(e) for e in self.entries.values() if e["phase"] == "processing" and e["uid"]]
            for e in todo:
                try:
                    state, err, detail = SketchfabClient(e["token"]).processing_state(e["uid"])
                except Exception as ex:          # network hiccup: try again next round
                    self.update(e["id"], error=f"checking status: {ex}"[:200])
                    continue
                if state == "SUCCEEDED":
                    self.update(e["id"], phase="done", state=state, error="", detail=detail)
                elif state == "FAILED":
                    msg = err or "Sketchfab couldn't process the file"
                    if e["kind"] == "reupload":
                        msg += " - the previous version is still online"
                    self.update(e["id"], phase="failed", state=state, error=msg, detail=detail)
                elif time.time() - e.get("processing_since", e["started"]) > GIVE_UP_AFTER:
                    self.update(e["id"], phase="failed", error="still processing after 90 min - check on Sketchfab")
                elif state != e["state"] or e["error"]:
                    self.update(e["id"], state=state or e["state"], error="")


def describe(e):
    """Human status text for an entry."""
    p = e["phase"]
    if p == "queued":
        return "Waiting"
    if p == "packing":
        return "Packing files"
    if p == "uploading":
        mb = lambda n: f"{n / 1048576:.1f}"
        if e["pct"] >= 0.999:
            return f"Sent {mb(e['total'])} MB, waiting for Sketchfab to accept it"
        return f"Uploading {e['pct'] * 100:.0f}%  ({mb(e['sent'])} / {mb(e['total'])} MB)"
    if p == "processing":
        s = {"PENDING": "Waiting in Sketchfab's queue", "PROCESSING": "Sketchfab is processing"}.get(
            e["state"], "Sketchfab is processing")
        return s + (f"  ({e['error']})" if e["error"] else "")
    if p == "done":
        return "Done - new version is live" if e["kind"] == "reupload" else "Done"
    if p == "cancelled":
        return "Cancelled"
    return "Failed: " + (e["error"] or "unknown error")


def elapsed(e):
    secs = int((e["ended"] or time.time()) - e["started"])
    return f"{secs // 60}:{secs % 60:02d}"
