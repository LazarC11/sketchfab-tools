"""Thumbnail grid for the Models page.

Everything is painted on one canvas and only the rows on screen exist. A scrollable frame full of widgets tears
while scrolling on Windows, and breaks completely once its content is taller than 32767 px (the largest window
coordinate), which a few hundred models are enough to reach."""

import tkinter as tk
import tkinter.font
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

import customtkinter as ctk

from ui import theme as T
from ui.theme import C


class ModelGrid(ctk.CTkFrame):
    COLS = 4
    CACHE = 96              # sharp thumbnails kept in memory

    def __init__(self, master, app, thumbs, describe, on_click, on_double):
        """describe(model) -> (meta text, color)"""
        super().__init__(master, fg_color=C["card"], corner_radius=6)
        self.app, self.thumbs, self.describe = app, thumbs, describe
        self.models, self.index, self.selected = [], {}, set()
        self.drawn = {}                     # position -> uid
        self.images = OrderedDict()         # (path, w, h) -> PhotoImage
        self.loading = set()
        self.wanted = set()                 # what's on screen; read by the workers to skip stale jobs
        self.pool = ThreadPoolExecutor(max_workers=3)
        self._wheel_rest = 0.0
        self._layout_job = None

        self.canvas = tk.Canvas(self, bg=C["card"], highlightthickness=0, bd=0, yscrollincrement=1,
                                width=100, height=100)
        self.bar = ctk.CTkScrollbar(self, command=self._on_bar, button_color=C["border"],
                                    button_hover_color=C["faint"])
        self.bar.pack(side="right", fill="y", padx=(0, 2), pady=6)
        self.canvas.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.bind("<Configure>", self._on_configure)
        self.canvas.bind("<MouseWheel>", lambda e: self._on_wheel(e.delta / 120))
        self.canvas.bind("<Button-4>", lambda e: self._on_wheel(1))
        self.canvas.bind("<Button-5>", lambda e: self._on_wheel(-1))
        self.canvas.bind("<Button-1>", lambda e: self._hit(e, on_click, True))
        self.canvas.bind("<Double-Button-1>", lambda e: self._hit(e, on_double, False))
        self._measure()

    # ---------------------------------------------------------- content
    def set_models(self, models):
        self.models = list(models)
        self.index = {m["uid"]: i for i, m in enumerate(self.models)}
        self._relayout()

    def set_selection(self, uids):
        uids = set(uids)
        changed, self.selected = uids ^ self.selected, uids
        for i, uid in self.drawn.items():
            if uid in changed:
                self.canvas.itemconfigure(f"bg{i}", outline=C["accent"] if uid in uids else C["card2"])

    def refresh(self, uid):
        """Repaint one card (upload progress, new thumbnail)."""
        i = self.index.get(uid)
        if i in self.drawn:
            self._unpaint(i)
            self._paint(i)

    # ---------------------------------------------------------- geometry (real screen pixels)
    def _measure(self):
        s = self.scale = self._get_widget_scaling()
        self.view_w = self.canvas.winfo_width()
        self.gap = round(5 * s)
        self.cell_w = max(round(150 * s), self.view_w // self.COLS)
        self.card_w = self.cell_w - 2 * self.gap
        self.edge = max(1, round(2 * s))
        self.img_w = self.card_w - 2 * self.edge
        self.img_h = self.img_w * 9 // 16
        self.card_h = self.edge + self.img_h + round(53 * s)
        self.cell_h = self.card_h + 2 * self.gap
        # tk.Font objects also measure text, so long names are cut to the real width
        self.name_font = tk.font.Font(self, family=T.FONT, size=-round(13 * s), weight="bold")
        self.meta_font = tk.font.Font(self, family=T.FONT, size=-round(11 * s))

    def _on_configure(self, e):
        if e.width == self.view_w:
            self._update_region()
            self._render()
            return
        if self._layout_job:
            self.after_cancel(self._layout_job)
        self._layout_job = self.after(60, self._relayout)

    def _set_scaling(self, *args, **kw):
        super()._set_scaling(*args, **kw)
        if hasattr(self, "cell_h"):
            self._relayout()

    def _relayout(self):
        if self._layout_job:
            self.after_cancel(self._layout_job)
            self._layout_job = None
        top_row = self.canvas.canvasy(0) / self.cell_h
        self._measure()
        self.canvas.delete("all")
        self.drawn.clear()
        self._update_region()
        self._scroll_by(round(top_row * self.cell_h - self.canvas.canvasy(0)))   # same row stays on top

    def _update_region(self):
        rows = -(-len(self.models) // self.COLS)
        h = max(rows * self.cell_h, self.canvas.winfo_height())     # no scrolling when everything fits
        self.canvas.configure(scrollregion=(0, 0, self.view_w, h))

    # ---------------------------------------------------------- scrolling
    def _scroll_by(self, px):
        if px:
            self.canvas.yview_scroll(px, "units")
        self._render()                      # before Tk repaints, so no empty rows flash up

    def _on_wheel(self, notches):
        px = -notches * 90 * self.scale + self._wheel_rest      # touchpads send fractions of a notch
        self._wheel_rest = px - int(px)
        self._scroll_by(int(px))

    def _on_bar(self, *args):
        if args[0] == "scroll":             # wheel over the scrollbar: 3 units per notch
            self._scroll_by(round(int(args[1]) * 30 * self.scale))
        else:
            self.canvas.yview(*args)
            self._render()

    # ---------------------------------------------------------- painting
    def _render(self):
        top = self.canvas.canvasy(0)
        first = max(0, int(top // self.cell_h)) * self.COLS
        last = min(len(self.models), (int((top + self.canvas.winfo_height()) // self.cell_h) + 1) * self.COLS)
        self.wanted = {self.models[i]["uid"] for i in range(first, last)}
        for i in [i for i in self.drawn if not first <= i < last]:
            self._unpaint(i)
        for i in range(first, last):
            if i not in self.drawn:
                self._paint(i)

    def _unpaint(self, i):
        self.canvas.delete(f"card{i}")
        del self.drawn[i]

    def _paint(self, i):
        m, cv, s = self.models[i], self.canvas, self.scale
        uid, tag = m["uid"], f"card{i}"
        self.drawn[i] = uid
        x = (i % self.COLS) * self.cell_w + self.gap
        y = (i // self.COLS) * self.cell_h + self.gap
        half = self.edge / 2
        x0, y0, x1, y1, r = x + half, y + half, x + self.card_w - half, y + self.card_h - half, 6 * s
        cv.create_polygon(x0, y0, x0 + r, y0, x0 + r, y0, x1 - r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y0 + r,
                          x1, y1 - r, x1, y1 - r, x1, y1, x1 - r, y1, x1 - r, y1, x0 + r, y1, x0 + r, y1, x0, y1,
                          x0, y1 - r, x0, y1 - r, x0, y0 + r, x0, y0 + r,
                          smooth=True, fill=C["card2"], width=self.edge,
                          outline=C["accent"] if uid in self.selected else C["card2"], tags=(tag, f"bg{i}"))
        ix, iy = x + self.edge, y + self.edge
        img = self._image(m)
        if img:
            cv.create_image(ix, iy, image=img, anchor="nw", tags=tag)
        else:
            cv.create_rectangle(ix, iy, ix + self.img_w, iy + self.img_h, fill=C["border"], width=0, tags=tag)
        tx, ty = x + round(10 * s), iy + self.img_h
        meta, color = self.describe(m)
        cv.create_text(tx, ty + round(18 * s), text=self._fit(m.get("name") or "(no name)"), anchor="w",
                       font=self.name_font, fill=C["text"], tags=tag)
        cv.create_text(tx, ty + round(36 * s), text=meta, anchor="w", font=self.meta_font, fill=color, tags=tag)

    def _fit(self, name):
        room = self.card_w - round(20 * self.scale)
        name = " ".join(name.split())[:200]
        if self.name_font.measure(name) <= room:
            return name
        lo, hi = 0, len(name)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.name_font.measure(name[:mid] + "…") <= room:
                lo = mid
            else:
                hi = mid - 1
        return name[:lo].rstrip() + "…"

    # ---------------------------------------------------------- thumbnails
    def _image(self, m):
        """The thumbnail if it's in memory; otherwise it's fetched/resized in the background, then repainted."""
        uid = m["uid"]
        path = self.thumbs.get(m, lambda p: self.app.q.put(("call", self.refresh, (uid,))))
        if not path:
            return None
        key = (path, self.img_w, self.img_h)
        if key in self.images:
            self.images.move_to_end(key)
            return self.images[key]
        if key not in self.loading:
            self.loading.add(key)
            self.pool.submit(self._load, uid, key)
        return None

    def _load(self, uid, key):              # worker thread: no Tk calls here
        im = None
        skipped = uid not in self.wanted    # scrolled past already
        if not skipped:
            try:
                from PIL import Image, ImageOps
                with Image.open(key[0]) as src:
                    # one Lanczos resize to the exact screen pixels keeps it sharp on scaled displays
                    im = ImageOps.fit(src.convert("RGB"), key[1:], method=Image.LANCZOS)
            except Exception:
                pass                        # unreadable file: the placeholder stays
        self.app.q.put(("call", self._loaded, (uid, key, im, skipped)))

    def _loaded(self, uid, key, im, skipped):
        self.loading.discard(key)
        if im is not None:
            from PIL import ImageTk
            self.images[key] = ImageTk.PhotoImage(im, master=self.canvas)
            while len(self.images) > self.CACHE:
                self.images.popitem(last=False)
        if im is not None or skipped:       # skipped, but maybe scrolled back to in the meantime
            self.refresh(uid)

    def _hit(self, e, callback, with_event):
        x, y = self.canvas.canvasx(e.x), self.canvas.canvasy(e.y)
        col, row = int(x // self.cell_w), int(y // self.cell_h)
        i = row * self.COLS + col
        inside = (self.gap <= x % self.cell_w < self.gap + self.card_w
                  and self.gap <= y % self.cell_h < self.gap + self.card_h)
        if col < self.COLS and i < len(self.models) and inside:
            uid = self.models[i]["uid"]
            callback(uid, e) if with_event else callback(uid)

    def destroy(self):
        self.pool.shutdown(wait=False, cancel_futures=True)
        super().destroy()
