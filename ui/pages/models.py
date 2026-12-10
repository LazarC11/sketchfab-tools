import csv
import os
import re
import webbrowser
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.sketchfab_api import Cancelled, best_thumbnail_url, is_draft
from ui import theme as T
from ui.pages.base import Page
from ui.theme import C

APP = "Sketchfab Tools"


def safe_filename(s):
    return re.sub(r'[<>:"/\\|?*]', "_", s).strip() or "model"


def split_tags(text):
    return [t.strip().replace(" ", "-") for t in re.split(r"[,\n;]+|\s+", text or "") if t.strip()]


def _days_left(m):
    from datetime import datetime, timezone
    try:
        c = datetime.fromisoformat((m.get("createdAt") or "").replace("Z", "+00:00"))
        if c.tzinfo is None:
            c = c.replace(tzinfo=timezone.utc)
        return 30 - (datetime.now(timezone.utc) - c).days
    except ValueError:
        return None


SORTS = {
    "Newest first": (lambda m: m.get("createdAt") or "", True),
    "Oldest first": (lambda m: m.get("createdAt") or "", False),
    "Name A-Z": (lambda m: (m.get("name") or "").lower(), False),
    "Most viewed": (lambda m: m.get("viewCount") or 0, True),
    "Drafts expiring": (lambda m: (_days_left(m) if is_draft(m) and _days_left(m) is not None else 999), False),
}


class ModelCard(ctk.CTkFrame):
    """Thumbnail card for the grid view. Width is set by the page so 4 cards fill a row."""
    COLS = 4
    _placeholders = {}

    @staticmethod
    def height_for(w):
        return int(w * 9 / 16)

    @classmethod
    def placeholder(cls, w, h):
        if (w, h) not in cls._placeholders:
            from PIL import Image
            cls._placeholders[(w, h)] = ctk.CTkImage(Image.new("RGB", (32, 18), "#2d2f37"), size=(w, h))
        return cls._placeholders[(w, h)]

    def __init__(self, master, page, model, w):
        super().__init__(master, fg_color=C["card2"], corner_radius=6, border_width=2, border_color=C["card2"])
        self.page = page
        self.uid = model["uid"]
        self.w = w
        self._ctkimg = None
        self._path = None
        self._sharpen_job = None
        self._full_name = ""
        h = self.height_for(w)
        self.img = ctk.CTkLabel(self, text="", image=self.placeholder(w, h), width=w, height=h)
        self.img.pack(padx=2, pady=(2, 0))
        self.name = ctk.CTkLabel(self, text="", font=T.font(13, "bold"), text_color=C["text"], anchor="w",
                                 width=w - 16, height=20)
        self.name.pack(anchor="w", padx=10, pady=(8, 0))
        self.meta = ctk.CTkLabel(self, text="", font=T.font(11), text_color=C["muted"], anchor="w",
                                 width=w - 16, height=16)
        self.meta.pack(anchor="w", padx=10, pady=(0, 9))
        for wid in (self, self.img, self.name, self.meta):
            wid.bind("<Button-1>", lambda e: page.card_clicked(self.uid, e))
            wid.bind("<Double-Button-1>", lambda e: page.card_double(self.uid))
        self.update_model(model)

    def _fit_name(self):
        n = self._full_name
        limit = max(12, self.w // 8)
        self.name.configure(text=n if len(n) <= limit else n[:limit - 1] + "…")

    def set_size(self, w):
        if w == self.w:
            return
        self.w = w
        h = self.height_for(w)
        if self._ctkimg is not None:
            self._ctkimg.configure(size=(w, h))           # quick stretch while the window is being resized …
            self.img.configure(width=w, height=h)
            if self._sharpen_job:
                self.after_cancel(self._sharpen_job)
            self._sharpen_job = self.after(300, lambda: self._path and self.set_image(self._path))  # … then crisp
        else:
            self.img.configure(width=w, height=h, image=self.placeholder(w, h))
        self.name.configure(width=w - 16)
        self.meta.configure(width=w - 16)
        self._fit_name()

    def update_model(self, m):
        self._full_name = m.get("name") or "(no name)"
        self._fit_name()
        d = is_draft(m)
        if d:
            left = _days_left(m)
            txt = "DRAFT" + (f"  ·  {left} days left" if left is not None else "")
            self.meta.configure(text=txt, text_color=C["danger"] if left is not None and left <= 3 else C["warn"])
        else:
            views = m.get("viewCount") or 0
            faces = m.get("faceCount")
            extra = f"  ·  {faces / 1000:.0f}k faces" if isinstance(faces, int) else ""
            self.meta.configure(text=f"{views} views{extra}", text_color=C["muted"])
        running = self.page.app.tracker.active_for(self.uid)
        if running:
            self.show_progress(running)
        path = self.page.thumbs.get(m, lambda p, u=self.uid: self.page.app.q.put(
            ("call", self.page.thumb_ready, (u, p))))
        if path:
            self.set_image(path)

    def set_image(self, path):
        self._path, self._sharpen_job = path, None
        try:
            from PIL import Image, ImageOps
            w, h = self.w, self.height_for(self.w)
            try:
                scale = ctk.ScalingTracker.get_widget_scaling(self)   # Windows display scaling (125 %, 150 % …)
            except Exception:
                scale = 1.0
            # crop + resize once, with Lanczos, to the exact screen pixels - customtkinter's own resize is
            # then a no-op instead of a second, softer resample
            px = (max(1, round(w * scale)), max(1, round(h * scale)))
            src = Image.open(path).convert("RGB")
            im = ImageOps.fit(src, px, method=Image.LANCZOS)
            self._ctkimg = ctk.CTkImage(im, size=(w, h))
            self.img.configure(image=self._ctkimg)
        except Exception:
            pass

    def set_selected(self, on):
        self.configure(border_color=C["accent"] if on else C["card2"])

    def show_progress(self, e):
        if e["phase"] == "uploading":
            txt = f"UPLOADING  {e['pct'] * 100:.0f}%"
        elif e["phase"] == "processing":
            txt = "PROCESSING ON SKETCHFAB…"
        else:
            txt = "WAITING TO UPLOAD"
        self.meta.configure(text=txt, text_color=C["accent"])


class ModelsPage(Page):
    key = "models"
    title = "Models"
    subtitle = "All models and drafts on the account. Double-click to view in 3D; select several to publish, rename or edit."
    icon = "models"

    def build(self):
        from core.accounts import config_dir
        from core.thumbs import ThumbCache
        self.by_iid = {}
        self.cards = {}
        self.order = []
        self.anchor = None
        self.grid_cols = 0
        self.card_w = 232
        self._laid_out = []
        self._layout_job = None
        self.thumbs = ThumbCache(config_dir() / "thumbs")
        self.placeholder = None

        bar = T.hrow(self, pady=(0, 12))
        self.search = ctk.CTkEntry(bar, width=260, height=34, corner_radius=6, border_width=0,
                                   fg_color=C["card2"], font=T.font(13), placeholder_text="Search models")
        self.search.pack(side="left", padx=(0, 12))
        self.search.bind("<KeyRelease>", lambda e: self.fill())
        self.state = T.segmented(bar, ["All", "Drafts", "Published"], command=lambda v: self.fill())
        self.sort = ctk.CTkOptionMenu(bar, values=list(SORTS), width=150, height=32, corner_radius=6,
                                      fg_color=C["card2"], button_color=C["card2"], button_hover_color=C["border"],
                                      font=T.font(12), dropdown_font=T.font(12), command=lambda v: self.fill())
        self.sort.set(self.store.setting("models_sort", "Newest first"))
        self.sort.pack(side="left")
        T.secondary(bar, "Refresh", lambda: self.app.load_models(), width=90, side="right")
        self.view = T.segmented(bar, ["Grid", "List"], self.store.setting("models_view", "Grid"),
                                command=self.set_view, side="right")
        self.count = T.muted(bar, "", side="right", padx=(0, 12))

        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True)
        self.table = T.Table(self.body, ("Name", "Status", "Created", "Views", "Faces", "UID"),
                             (380, 100, 110, 80, 100, 240), height=14)
        t = self.table.tree
        t.bind("<<TreeviewSelect>>", lambda e: self.on_select())
        t.bind("<Double-1>", lambda e: self.view_selected())
        t.bind("<Control-a>", lambda e: (t.selection_set(t.get_children()), "break")[1])
        self.gridf = ctk.CTkScrollableFrame(self.body, fg_color=C["card"], corner_radius=6,
                                            scrollbar_button_color=C["border"],
                                            scrollbar_button_hover_color=C["faint"])
        self.body.bind("<Configure>", lambda e: self._schedule_layout())
        self.grid_empty = ctk.CTkLabel(self.body, text="", font=T.font(13), text_color=C["faint"],
                                       fg_color=C["card"])

        act = ctk.CTkFrame(self, fg_color=C["card"], corner_radius=6)
        act.pack(fill="x", pady=(12, 0))
        inner = T.hrow(act, pady=10)
        inner.pack_configure(padx=12)
        self.sel_label = ctk.CTkLabel(inner, text="", font=T.font(13, "bold"), text_color=C["text"], width=120,
                                      anchor="w")
        self.sel_label.pack(side="left", padx=(4, 8))
        self.btn_publish = T.primary(inner, "Publish", self.publish_selected, width=86)
        self.btn_view = T.secondary(inner, "View 3D", self.view_selected, width=80)
        self.btn_reup = T.secondary(inner, "Reupload…", self.reupload_dialog, width=92)
        self.btn_rename = T.secondary(inner, "Rename…", self.rename_dialog, width=84)
        self.btn_edit = T.secondary(inner, "Details…", self.details_dialog, width=80)
        self.btn_3d = T.secondary(inner, "3D settings ↗", self.edit_3d_selected, width=108)
        self.btn_more = T.secondary(inner, "More  ▾", self.more_menu, width=76)
        self.btn_delete = T.danger(inner, "Delete…", self.delete_selected, width=84, side="right")
        self.set_view(self.view.get())

    # ---------------------------------------------------------- data
    def on_models_changed(self):
        self.fill()

    def on_show(self):
        if not self.app.models and self.store.accounts and not self.app.busy():
            self.app.load_models()

    def filtered(self):
        text = self.search.get().strip().lower()
        state = self.state.get()
        out = []
        for m in self.app.models:
            d = is_draft(m)
            if (state == "Drafts" and d is not True) or (state == "Published" and d is not False):
                continue
            if text and text not in (m.get("name") or "").lower():
                continue
            out.append(m)
        key, rev = SORTS.get(self.sort.get(), SORTS["Newest first"])
        out.sort(key=key, reverse=rev)
        return out

    def empty_text(self, shown):
        if not self.store.accounts:
            return "Add a Sketchfab account under Accounts to get started."
        if not self.app.models:
            return "No models loaded yet - press Refresh."
        return "" if shown else "Nothing matches the filter."

    def fill(self):
        self.store.set_setting("models_sort", self.sort.get())
        keep = set(self.table.tree.selection())
        self.table.clear()
        self.by_iid = {}
        shown = self.filtered()
        self.order = [m["uid"] for m in shown]
        for m in shown:
            d = is_draft(m)
            faces = m.get("faceCount")
            self.table.insert((m.get("name", ""), "Draft" if d else ("Published" if d is False else "?"),
                               (m.get("createdAt") or "")[:10], m.get("viewCount", ""),
                               f"{faces:,}" if isinstance(faces, int) else "", m["uid"]),
                              iid=m["uid"], tags=("draft",) if d else ())
            self.by_iid[m["uid"]] = m
        sel = [u for u in keep if u in self.by_iid]
        if sel:
            self.table.tree.selection_set(sel)
        total = len(self.app.models)
        self.count.configure(text=f"{len(shown)} of {total}" if total else "")
        self.table.show_empty(self.empty_text(shown))
        if self.view.get() == "Grid":
            self.fill_grid()
        self.update_actions()

    # ---------------------------------------------------------- grid
    def set_view(self, v):
        self.store.set_setting("models_view", v)
        if v == "Grid":
            self.table.pack_forget()
            self.gridf.pack(fill="both", expand=True)
        else:
            self.gridf.pack_forget()
            self.grid_empty.place_forget()
            self.table.pack(fill="both", expand=True)
        self.fill()

    def fill_grid(self):
        alive = set(self.by_iid)
        for uid in list(self.cards):
            if uid not in alive:
                self.cards.pop(uid).destroy()
        for uid in self.order:
            m = self.by_iid[uid]
            card = self.cards.get(uid)
            if card is None:
                card = ModelCard(self.gridf, self, m, self.card_w)
                self.cards[uid] = card
            else:
                card.update_model(m)
        self.grid_cols = 0
        self.layout_grid()
        text = self.empty_text(self.order)
        if text:
            self.grid_empty.configure(text=text)
            self.grid_empty.place(relx=0.5, rely=0.4, anchor="center")
        else:
            self.grid_empty.place_forget()
        self.refresh_card_selection()

    def _schedule_layout(self):
        if getattr(self, "_layout_job", None):
            self.after_cancel(self._layout_job)
        self._layout_job = self.after(80, self.layout_grid)

    def layout_grid(self):
        self._layout_job = None
        if self.view.get() != "Grid":
            return
        scale = self.gridf._get_widget_scaling()
        width = self.body.winfo_width() / scale - 30          # minus scrollbar and inner padding
        if width < 300:                                       # not laid out yet
            self.after(100, self.layout_grid)
            return
        cols = ModelCard.COLS
        card_w = max(140, int(width / cols) - 10 - 4)         # 2 x 5 px gap, 2 x 2 px border
        if card_w != self.card_w:
            self.card_w = card_w
            for card in self.cards.values():
                card.set_size(card_w)
        if self.grid_cols == cols and self._laid_out == self.order:
            return
        self.grid_cols = cols
        self._laid_out = list(self.order)
        shown = set(self.order)
        for uid, card in self.cards.items():
            if uid not in shown:
                card.grid_forget()
        for i, uid in enumerate(self.order):
            self.cards[uid].grid(row=i // cols, column=i % cols, padx=5, pady=5, sticky="n")

    def card_clicked(self, uid, event):
        t = self.table.tree
        ctrl, shift = bool(event.state & 0x4), bool(event.state & 0x1)
        cur = set(t.selection())
        if shift and self.anchor in self.order:
            a, b = sorted((self.order.index(self.anchor), self.order.index(uid)))
            t.selection_set(self.order[a:b + 1])
        elif ctrl:
            t.selection_set(list(cur ^ {uid}))
            self.anchor = uid
        else:
            t.selection_set([uid])
            self.anchor = uid

    def card_double(self, uid):
        self.table.tree.selection_set([uid])
        self.view_selected()

    def refresh_card_selection(self):
        sel = set(self.table.tree.selection())
        for uid, card in self.cards.items():
            card.set_selected(uid in sel)

    def thumb_ready(self, uid, path):
        card = self.cards.get(uid)
        if card:
            card.set_image(path)

    # ---------------------------------------------------------- selection / actions
    def on_select(self):
        self.update_actions()
        self.refresh_card_selection()
        sel = self.selected(need=False)
        if len(sel) == 1:
            self.app.viewer.follow(sel[0])

    def selected(self, need=True):
        sel = [self.by_iid[i] for i in self.table.tree.selection() if i in self.by_iid]
        if need and not sel:
            messagebox.showinfo(APP, "Select one or more models first (Ctrl/Shift-click, Ctrl+A).")
        return sel

    def update_actions(self):
        sel = self.selected(need=False)
        n = len(sel)
        self.sel_label.configure(text=f"{n} selected" if n else "Nothing selected",
                                 text_color=C["text"] if n else C["faint"])
        st = "normal" if n else "disabled"
        for b in (self.btn_rename, self.btn_edit, self.btn_delete, self.btn_view, self.btn_3d):
            b.configure(state=st)
        drafts = sum(1 for m in sel if is_draft(m))
        self.btn_publish.configure(state="normal" if drafts else "disabled",
                                   text=f"Publish {drafts}" if drafts else "Publish",
                                   fg_color=C["accent"] if drafts else C["card2"],
                                   text_color_disabled=C["faint"])

    def update_local(self, uid, **fields):
        for m in self.app.models:
            if m["uid"] == uid:
                m.update(fields)

    def reupload_dialog(self):
        if not self.app.models:
            messagebox.showinfo(APP, "Load your models first (Refresh).")
            return
        from ui.pages.reupload import ReuploadDialog
        ReuploadDialog(self)

    def view_selected(self):
        sel = self.selected()
        if sel:
            self.app.viewer.show_model(sel[0])

    def more_menu(self):
        t = self.table.tree
        T.popup_menu(self.btn_more, [
            ("Select all", lambda: t.selection_set(t.get_children())),
            None,
            ("Log in to Sketchfab in the viewer (needed for drafts)", self.app.viewer.login),
            ("Open in browser", self.open_selected),
            ("Edit 3D settings in browser", self.edit_3d_selected),
            ("Edit properties in browser (price, license, labels)", self.properties_selected),
            ("Save thumbnails…", self.save_thumbnails),
            ("Export list as CSV…", self.export_csv),
        ])

    # ---------------------------------------------------------- dialogs
    def _dialog(self, title, size):
        win = ctk.CTkToplevel(self, fg_color=C["bg"])
        win.title(title)
        win.geometry(size)
        win.transient(self.winfo_toplevel())
        win.after(50, win.grab_set)
        return win

    def rename_dialog(self):
        sel = self.selected()
        if not sel:
            return
        win = self._dialog(f"Rename {len(sel)} models", "920x640")
        wrap = ctk.CTkFrame(win, fg_color="transparent")
        wrap.pack(fill="both", expand=True, padx=20, pady=18)
        ctk.CTkLabel(wrap, text=f"Rename {len(sel)} models", font=T.font(20, "bold")).pack(anchor="w")
        T.muted(wrap, "Pattern first ({name} = current name, {n} = running number), then find/replace, "
                      "then prefix/suffix.", pady=(2, 12))
        card = T.Card(wrap)
        card.pack(fill="x")
        r = T.hrow(card.body)
        e_pat = T.field(r, "Pattern (optional)", 280, placeholder="e.g. Trebinje {n} - {name}")
        e_start = T.field(r, "Start", 60, "1")
        e_dig = T.field(r, "Digits", 60, "2")
        r = T.hrow(card.body)
        e_find = T.field(r, "Find", 200)
        e_rep = T.field(r, "Replace with", 200)
        e_pre = T.field(r, "Prefix", 150)
        e_suf = T.field(r, "Suffix", 150)
        use_re = T.switch(T.hrow(card.body, pady=0), "Find is a regular expression")
        table = T.Table(wrap, ("Current name", "New name"), (420, 420), height=9)
        table.pack(fill="both", expand=True, pady=12)
        plan = []

        def compute(*_):
            plan.clear()
            table.clear()
            try:
                start, digits = int(e_start.get() or 1), int(e_dig.get() or 2)
            except ValueError:
                start, digits = 1, 2
            for i, m in enumerate(sel):
                old = m.get("name", "")
                new = old
                if e_pat.get().strip():
                    new = e_pat.get().replace("{name}", old).replace("{n}", str(start + i).zfill(digits))
                if e_find.get():
                    try:
                        new = (re.sub(e_find.get(), e_rep.get(), new) if use_re.get()
                               else new.replace(e_find.get(), e_rep.get()))
                    except re.error:
                        pass
                new = (e_pre.get() + new + e_suf.get()).strip()
                plan.append((m, new))
                table.insert((old, new), tags=() if new != old else ("dim",))

        def apply():
            compute()
            changes = [(m, n) for m, n in plan if n and n != m.get("name")]
            if not changes:
                messagebox.showinfo(APP, "Nothing to rename.", parent=win)
                return
            win.destroy()

            def job(ctx):
                c = self.app.client(ctx)
                for i, (m, new) in enumerate(changes, 1):
                    ctx.progress(i - 1, len(changes), f"Renaming {m.get('name')}")
                    status, msg = c.rename(m["uid"], new)
                    ctx.log(f"{m.get('name')}  →  {new}   [{status}{' ' + msg if msg else ''}]")
                    if status == "ok":
                        ctx.ui(self.update_local, m["uid"], name=new)
            self.app.run_task(f"Renaming {len(changes)} models", job, on_done=lambda r: self.fill())

        for e in (e_find, e_rep, e_pre, e_suf, e_pat, e_start, e_dig):
            e.bind("<KeyRelease>", compute)
        use_re.configure(command=compute)
        r = T.hrow(wrap, pady=0)
        T.primary(r, "Rename on Sketchfab", apply, width=170, side="right")
        T.ghost(r, "Cancel", win.destroy, width=80, side="right")
        compute()

    def details_dialog(self):
        sel = self.selected()
        if not sel:
            return
        win = self._dialog(f"Edit {len(sel)} models", "720x560")
        wrap = ctk.CTkFrame(win, fg_color="transparent")
        wrap.pack(fill="both", expand=True, padx=20, pady=18)
        ctk.CTkLabel(wrap, text=f"Edit details of {len(sel)} model(s)", font=T.font(20, "bold")).pack(anchor="w")
        T.muted(wrap, "Only the parts you switch on are changed.", pady=(2, 12))
        c1 = T.Card(wrap)
        c1.pack(fill="x")
        do_desc = T.switch(T.hrow(c1.body, pady=(0, 6)), "Set description")
        desc = ctk.CTkTextbox(c1.body, height=110, corner_radius=6, fg_color=C["card2"], border_width=0,
                              border_color=C["border"], font=T.font(13))
        desc.pack(fill="x")
        if len(sel) == 1:
            desc.insert("1.0", sel[0].get("description") or "")
        c2 = T.Card(wrap)
        c2.pack(fill="x", pady=12)
        r = T.hrow(c2.body, pady=(0, 6))
        do_tags = T.switch(r, "Set tags")
        tag_mode = T.segmented(r, ["Add to existing", "Replace all"], side="right")
        tags_e = ctk.CTkEntry(c2.body, height=34, corner_radius=6, fg_color=C["card2"], border_width=0,
                              border_color=C["border"], font=T.font(13),
                              placeholder_text="photogrammetry, heritage, montenegro")
        tags_e.pack(fill="x")
        T.muted(c2.body, "Comma or space separated. Sketchfab allows up to 42 tags.", 11, pady=(6, 0))

        def apply():
            set_desc, set_tags = do_desc.get(), do_tags.get()
            if not (set_desc or set_tags):
                messagebox.showinfo(APP, "Switch on what you want to change.", parent=win)
                return
            new_desc = desc.get("1.0", "end").strip()
            new_tags = split_tags(tags_e.get())
            mode = tag_mode.get()
            win.destroy()

            def job(ctx):
                c = self.app.client(ctx)
                for i, m in enumerate(sel, 1):
                    ctx.progress(i - 1, len(sel), f"Updating {m.get('name')}")
                    fields = {}
                    if set_desc:
                        fields["description"] = new_desc
                    if set_tags:
                        existing = [t.get("name") if isinstance(t, dict) else str(t) for t in (m.get("tags") or [])]
                        tags = new_tags if mode == "Replace all" else existing + [t for t in new_tags
                                                                                    if t not in existing]
                        fields["tags"] = tags[:42]
                    status, msg = c.update_fields(m["uid"], fields)
                    ctx.log(f"{m.get('name')}: {status} {msg}")
            self.app.run_task(f"Updating {len(sel)} models", job)

        r = T.hrow(wrap, pady=0)
        T.primary(r, "Apply on Sketchfab", apply, width=170, side="right")
        T.ghost(r, "Cancel", win.destroy, width=80, side="right")

    # ---------------------------------------------------------- actions
    def publish_selected(self):
        sel = [m for m in self.selected() if is_draft(m)]
        if not sel:
            return
        if not messagebox.askyesno(APP, f"Publish {len(sel)} draft(s)?\n\nView-only models use one upload "
                                        "credit each. It stops when Sketchfab refuses."):
            return
        self.app.run_task(f"Publishing {len(sel)} drafts", publish_job, self.app, sel, 2.0,
                          on_done=lambda r: self.app.pages["drafts"].after_publish())

    def delete_selected(self):
        sel = self.selected()
        if not sel:
            return
        names = "\n".join(f"• {m.get('name')}" for m in sel[:12]) + (
            f"\n… and {len(sel) - 12} more" if len(sel) > 12 else "")
        if not messagebox.askyesno(APP, f"Permanently delete {len(sel)} model(s) from Sketchfab?\n\n{names}\n\n"
                                        "This cannot be undone.", icon="warning"):
            return

        def job(ctx):
            c = self.app.client(ctx)
            gone = []
            for i, m in enumerate(sel, 1):
                ctx.progress(i - 1, len(sel), f"Deleting {m.get('name')}")
                status, msg = c.delete(m["uid"])
                ctx.log(f"{'deleted' if status == 'ok' else 'FAILED '}  {m.get('name')} {msg}")
                if status == "ok":
                    gone.append(m["uid"])
            return gone

        def done(gone):
            self.app.models = [m for m in self.app.models if m["uid"] not in set(gone)]
            self.fill()
        self.app.run_task(f"Deleting {len(sel)} models", job, on_done=done)

    def save_thumbnails(self):
        sel = self.selected()
        if not sel:
            return
        dest = filedialog.askdirectory(title="Save thumbnails to…", initialdir=self.store.setting("thumb_dir") or None)
        if not dest:
            return
        self.store.set_setting("thumb_dir", dest)

        def job(ctx):
            c = self.app.client(ctx)
            for i, m in enumerate(sel, 1):
                ctx.progress(i - 1, len(sel), f"Thumbnail {m.get('name')}")
                url = best_thumbnail_url(m)
                if not url:
                    ctx.log(f"no thumbnail yet: {m.get('name')}")
                    continue
                ext = os.path.splitext(url.split("?")[0])[1] or ".jpeg"
                c.download(url, os.path.join(dest, f"{safe_filename(m.get('name', ''))}_{m['uid'][:8]}{ext}"))
            ctx.log(f"Saved thumbnails to {dest}")
        self.app.run_task("Saving thumbnails", job)

    def edit_3d_selected(self):
        from core.sketchfab_api import edit_url
        for m in self.selected()[:10]:
            webbrowser.open(edit_url(m["uid"]))

    def properties_selected(self):
        for m in self.selected()[:10]:
            webbrowser.open(m.get("viewerUrl") or f"https://sketchfab.com/3d-models/{m['uid']}")

    def open_selected(self):
        for m in self.selected()[:10]:
            webbrowser.open(m.get("viewerUrl") or f"https://sketchfab.com/models/{m['uid']}")

    def export_csv(self):
        rows = self.filtered()
        if not rows:
            messagebox.showinfo(APP, "Load the model list first.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")],
                                            initialfile="sketchfab_models.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["name", "uid", "status", "created", "published", "views", "likes", "faces",
                        "downloadable", "url"])
            for m in rows:
                w.writerow([m.get("name"), m["uid"], "draft" if is_draft(m) else "published", m.get("createdAt"),
                            m.get("publishedAt"), m.get("viewCount"), m.get("likeCount"), m.get("faceCount"),
                            m.get("isDownloadable"), m.get("viewerUrl")])
        self.app.log(f"Exported {len(rows)} rows to {path}")


def publish_job(ctx, app, drafts, delay):
    """Shared by Models and Drafts: publish until Sketchfab refuses."""
    import time
    c = app.client(ctx)
    n = 0
    for i, m in enumerate(drafts, 1):
        ctx.progress(i - 1, len(drafts), f"Publishing {m.get('name')}")
        status, msg = c.publish(m["uid"])
        if status == "ok":
            n += 1
            ctx.log(f"OK    {m.get('name')} {msg}")
            ctx.ui(_mark_published, app, m["uid"])
        elif status == "limit":
            ctx.log(f"STOP  {m.get('name')}: Sketchfab refused ({msg})")
            ctx.log("      Upload credits are probably used up for this month.")
            break
        else:
            ctx.log(f"FAIL  {m.get('name')}: {msg} → skipped")
        if i < len(drafts):
            for _ in range(int(delay * 5)):
                if ctx.cancelled():
                    raise Cancelled()
                time.sleep(0.2)
    ctx.log(f"Published {n} model(s).")
    return n


def _mark_published(app, uid):
    for m in app.models:
        if m["uid"] == uid:
            m["publishedAt"] = "now"
