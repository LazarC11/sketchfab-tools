from datetime import datetime, timezone
from tkinter import messagebox

import customtkinter as ctk

from core.sketchfab_api import is_draft
from ui import theme as T
from ui.pages.base import Page
from ui.pages.models import publish_job
from ui.theme import C

PLAN_CREDITS = {"basic": 10, "free": 10, "pro": 50, "plus": 50, "premium": 200}


def days_left(m):
    try:
        created = datetime.fromisoformat((m.get("createdAt") or "").replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return 30 - (datetime.now(timezone.utc) - created).days
    except ValueError:
        return None


class Stat(ctk.CTkFrame):
    def __init__(self, master, label):
        super().__init__(master, fg_color=C["card"], corner_radius=6, border_width=0, border_color=C["border"])
        self.value = ctk.CTkLabel(self, text="–", font=T.font(26, "bold"), text_color=C["text"], height=32)
        self.value.pack(anchor="w", padx=18, pady=(14, 0))
        ctk.CTkLabel(self, text=label, font=T.font(12), text_color=C["muted"]).pack(anchor="w", padx=18,
                                                                                    pady=(0, 14))

    def set(self, v, color=None):
        self.value.configure(text=str(v), text_color=color or C["text"])


class DraftsPage(Page):
    key = "drafts"
    title = "Publish drafts"
    subtitle = "Publishes drafts oldest-first until Sketchfab refuses, so none expire after 30 days."
    icon = "drafts"

    def build(self):
        stats = T.hrow(self, pady=(0, 12))
        self.s_drafts = Stat(stats, "drafts waiting")
        self.s_expiring = Stat(stats, "expire within 3 days")
        self.s_credits = Stat(stats, "monthly credits on your plan")
        for s in (self.s_drafts, self.s_expiring, self.s_credits):
            s.pack(side="left", fill="x", expand=True, padx=(0, 0 if s is self.s_credits else 12))

        card = T.Card(self, "Options", "Each view-only publish uses one credit. Drafts and public downloadable "
                                       "models are free.")
        card.pack(fill="x")
        r = T.hrow(card.body, pady=(0, 8))
        self.f_filter = T.field(r, "Only names containing", 220)
        self.f_max = T.field(r, "Max to publish", 110, placeholder="all")
        self.f_delay = T.field(r, "Pause between (s)", 110, "2")
        box = ctk.CTkFrame(r, fg_color="transparent")
        box.pack(side="left", pady=(21, 0))
        self.newest = T.switch(box, "Newest first")
        r = T.hrow(card.body, pady=0)
        T.primary(r, "Publish until limit", self.publish, width=170)
        T.secondary(r, "Refresh list", lambda: self.app.load_models(), width=120)

        self.table = T.Table(self, ("Created", "Name", "Expires in", "UID"), (120, 420, 110, 300), height=10,
                             stretch_col=1)
        self.table.pack(fill="both", expand=True, pady=(12, 0))
        self.table.tree.bind("<Double-1>", lambda e: self.view())
        self.f_filter.bind("<KeyRelease>", lambda e: self.fill())
        self.f_max.bind("<KeyRelease>", lambda e: self.fill())
        self.newest.configure(command=self.fill)
        self.fill()

    def on_models_changed(self):
        self.fill()

    def on_accounts_changed(self):
        plan = (self.app.current_plan() or "").lower()
        n = next((v for k, v in PLAN_CREDITS.items() if k in plan), None)
        self.s_credits.set(n if n else "?")

    def on_show(self):
        self.on_accounts_changed()
        if not self.app.models and self.store.accounts and not self.app.busy():
            self.app.load_models()

    def after_publish(self):
        for p in self.app.pages.values():
            if hasattr(p, "on_models_changed"):
                p.on_models_changed()

    def draft_list(self):
        text = self.f_filter.get().strip().lower()
        drafts = [m for m in self.app.models if is_draft(m) and text in (m.get("name") or "").lower()]
        drafts.sort(key=lambda m: m.get("createdAt") or "", reverse=bool(self.newest.get()))
        try:
            mx = int(self.f_max.get())
            drafts = drafts[:mx] if mx > 0 else drafts
        except ValueError:
            pass
        return drafts

    def fill(self):
        all_drafts = [m for m in self.app.models if is_draft(m)]
        self.s_drafts.set(len(all_drafts) if self.app.models else "–")
        expiring = [m for m in all_drafts if days_left(m) is not None and days_left(m) <= 3]
        self.s_expiring.set(len(expiring) if self.app.models else "–", C["danger"] if expiring else None)
        self.table.clear()
        for m in self.draft_list():
            left = days_left(m)
            self.table.insert(((m.get("createdAt") or "")[:10], m.get("name"),
                               f"{left} days" if left is not None else "", m["uid"]), iid=m["uid"],
                              tags=("bad",) if left is not None and left <= 3 else ())
        self.table.show_empty("" if self.table.tree.get_children() else
                              ("No drafts - everything is published." if self.app.models else
                               "Press Refresh list to load your models."))

    def view(self):
        sel = self.table.tree.selection()
        m = next((m for m in self.app.models if sel and m["uid"] == sel[0]), None)
        if m:
            self.app.viewer.show_model(m)

    def publish(self):
        def go():
            drafts = self.draft_list()
            if not drafts:
                self.app.log("No drafts to publish.")
                return
            if not messagebox.askyesno("Sketchfab Tools", f"Publish up to {len(drafts)} draft(s), "
                                       f"{'newest' if self.newest.get() else 'oldest'} first, until Sketchfab "
                                       "refuses?"):
                return
            try:
                delay = float(self.f_delay.get() or 2)
            except ValueError:
                delay = 2.0
            self.app.run_task("Publishing drafts", publish_job, self.app, drafts, delay,
                              on_done=lambda r: self.after_publish())
        self.app.load_models(then=go)
