import time
import webbrowser
from datetime import datetime

import customtkinter as ctk

from core.tracker import ACTIVE, describe, elapsed
from ui import theme as T
from ui.pages.base import Page
from ui.theme import C


class TransfersPage(Page):
    key = "transfers"
    title = "Transfers"
    subtitle = "Uploads and reuploads from this session: upload progress, then Sketchfab's processing."
    icon = "update"

    def build(self):
        bar = T.hrow(self, pady=(0, 12))
        self.summary = ctk.CTkLabel(bar, text="", font=T.font(13), text_color=C["muted"])
        self.summary.pack(side="left")
        T.ghost(bar, "Clear finished", lambda: self.app.tracker.clear_finished(), width=120, side="right")
        T.secondary(bar, "Edit 3D settings ↗", self.edit_3d, width=140, side="right")
        T.secondary(bar, "Open on Sketchfab", self.open_web, width=150, side="right")
        T.secondary(bar, "View 3D", self.view, width=90, side="right")

        self.table = T.Table(self, ("Model", "Type", "Status", "Progress", "Started", "Time"),
                             (200, 80, 560, 80, 64, 56), height=16, stretch_col=2, selectmode="browse")
        self.table.pack(fill="both", expand=True)
        self.table.tree.bind("<Double-1>", lambda e: self.view())
        self.table.tree.tag_configure("active", foreground=C["accent"])
        self.refresh()
        self.after(1000, self._tick)

    def _tick(self):
        # keep the time column moving while something runs
        if self.winfo_ismapped() and self.app.tracker.active_count():
            self.refresh()
        self.after(1000, self._tick)

    def refresh(self):
        if not hasattr(self, "table"):
            return
        entries = list(reversed(self.app.tracker.all()))
        sel = self.table.tree.selection()
        self.table.clear()
        for e in entries:
            if e["phase"] == "uploading":
                prog = f"{min(e['pct'] * 100, 99):.0f}%"
            elif e["phase"] == "processing":
                prog = "uploaded ✓"
            elif e["phase"] == "done":
                prog = "✓"
            else:
                prog = ""
            tag = {"done": "good", "failed": "bad", "cancelled": "dim"}.get(e["phase"], "active")
            self.table.insert((e["name"], e["kind"], describe(e), prog,
                               datetime.fromtimestamp(e["started"]).strftime("%H:%M"), elapsed(e)),
                              iid=str(e["id"]), tags=(tag,))
        if sel and self.table.tree.exists(sel[0]):
            self.table.tree.selection_set(sel)
        active = sum(1 for e in entries if e["phase"] in ACTIVE)
        failed = sum(1 for e in entries if e["phase"] == "failed")
        done = sum(1 for e in entries if e["phase"] == "done")
        self.summary.configure(text=(f"{active} running · {done} done" + (f" · {failed} failed" if failed else ""))
                               if entries else "")
        self.table.show_empty("" if entries else "Nothing yet. Uploads and reuploads show up here while they run.")

    def selected(self):
        sel = self.table.tree.selection()
        return self.app.tracker.get(int(sel[0])) if sel else None

    def view(self):
        e = self.selected()
        if e and e.get("uid"):
            m = next((m for m in self.app.models if m["uid"] == e["uid"]), None) or \
                (e.get("detail") or {"uid": e["uid"], "name": e["name"], "publishedAt": None})
            self.app.viewer.show_model(m)

    def edit_3d(self):
        from core.sketchfab_api import edit_url
        e = self.selected()
        if e and e.get("uid"):
            webbrowser.open(edit_url(e["uid"]))

    def open_web(self):
        e = self.selected()
        if e and e.get("uid"):
            url = (e.get("detail") or {}).get("viewerUrl") or f"https://sketchfab.com/models/{e['uid']}"
            webbrowser.open(url)
