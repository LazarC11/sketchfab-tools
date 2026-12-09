import os
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

from core import photo_tools as pt
from ui import theme as T
from ui.pages.base import Page
from ui.theme import C

APP = "Sketchfab Tools"
SORTS = {"Name": "name", "Capture time (EXIF)": "exif", "File modified": "modified"}


class PhotosPage(Page):
    key = "photos"
    title = "Photos"
    subtitle = "Prepare photogrammetry sets: consistent names and no blurry shots."
    icon = "photos"

    def build(self):
        self.plan = []
        self.blur = []
        top = T.hrow(self, pady=(0, 12))
        self.folder = T.path_field(top, "Photo folder", self.store.setting("photo_dir", ""), width=520,
                                   on_pick=lambda p: self.store.set_setting("photo_dir", p))
        box = ctk.CTkFrame(top, fg_color="transparent")
        box.pack(side="left", pady=(21, 0))
        self.view = T.segmented(box, ["Rename", "Blur check"], command=self.switch_view)

        # ---- rename view
        self.v_rename = ctk.CTkFrame(self, fg_color="transparent")
        card = T.Card(self.v_rename)
        card.pack(fill="x")
        r = T.hrow(card.body)
        self.pattern = T.field(r, "Pattern", 220, self.store.setting("photo_pattern", "{folder}_{n}"))
        self.start = T.field(r, "Start", 70, "1")
        self.digits = T.field(r, "Digits", 70, "4")
        self.sort = T.option(r, "Sort by", list(SORTS), width=190)
        r = T.hrow(card.body)
        self.masks = T.path_field(r, "Mask folder (optional - masks with matching names are renamed too)",
                                  width=520)
        T.muted(card.body, "Tokens: {n} number · {folder} folder name · {name} old name · {date} file date.   "
                           "RAW+JPG pairs share a number; IMG.jpg.mask.png and .xmp files move with their photo.",
                11, pady=(0, 10))
        r = T.hrow(card.body, pady=0)
        T.primary(r, "Rename", self.rename, width=110)
        T.secondary(r, "Preview", self.preview, width=100)
        T.ghost(r, "Undo last rename", self.undo, width=150)
        self.r_table = T.Table(self.v_rename, ("Current name", "New name", "Note"), (380, 380, 140), height=10)
        self.r_table.pack(fill="both", expand=True, pady=(12, 0))
        self.r_table.show_empty("Preview shows every file's new name before anything is renamed.")

        # ---- blur view
        self.v_blur = ctk.CTkFrame(self, fg_color="transparent")
        card = T.Card(self.v_blur, subtitle="Sharpness = variance of the Laplacian. Photos far below the set's "
                                            "median are probably motion-blurred or out of focus.")
        card.pack(fill="x")
        r = T.hrow(card.body, pady=0)
        T.primary(r, "Scan sharpness", self.scan_blur, width=140)
        T.muted(r, "Flag below", side="left", padx=(8, 6))
        self.thresh = ctk.CTkEntry(r, width=80, height=34, corner_radius=6, border_width=0,
                                   border_color=C["border"], fg_color=C["card2"], font=T.font(13),
                                   placeholder_text="auto")
        self.thresh.pack(side="left", padx=(0, 12))
        T.secondary(r, "Re-flag", self.fill_blur, width=80)
        T.secondary(r, "Move flagged to _blurry", self.move_blurry, width=190)
        self.blur_info = T.muted(r, "", side="left", padx=(8, 0))
        self.b_table = T.Table(self.v_blur, ("File", "Sharpness", "Note"), (420, 160, 200), height=12)
        self.b_table.pack(fill="both", expand=True, pady=(12, 0))
        self.b_table.show_empty("Scan a folder to rank photos by sharpness.")

        self.switch_view("Rename")

    def switch_view(self, v):
        (self.v_blur if v == "Rename" else self.v_rename).pack_forget()
        (self.v_rename if v == "Rename" else self.v_blur).pack(fill="both", expand=True)

    def get_folder(self):
        d = self.folder.get().strip()
        if not os.path.isdir(d):
            messagebox.showwarning(APP, "Pick the photo folder first.")
            return None
        self.store.set_setting("photo_dir", d)
        return d

    def _int(self, e, default):
        try:
            return int(e.get())
        except ValueError:
            return default

    # ---------------------------------------------------------- rename
    def preview(self):
        d = self.get_folder()
        if not d:
            return None
        self.store.set_setting("photo_pattern", self.pattern.get())
        self.plan = pt.plan_rename(d, self.pattern.get(), self._int(self.start, 1), self._int(self.digits, 4),
                                   SORTS[self.sort.get()])
        problems = pt.check_plan(self.plan)
        self.r_table.clear()
        for old, new in self.plan:
            self.r_table.insert((old.name, new.name, "unchanged" if old == new else ""),
                                tags=("dim",) if old == new else ())
        self.r_table.show_empty("" if self.plan else "No photos in this folder.")
        for p in problems[:10]:
            self.app.log(f"  problem: {p}")
        return problems

    def rename(self):
        problems = self.preview()
        if problems is None or not self.plan:
            return
        if problems:
            messagebox.showerror(APP, "Can't rename:\n" + "\n".join(problems[:8]))
            return
        masks = self.masks.get().strip()
        if not messagebox.askyesno(APP, f"Rename {len(self.plan)} photos{' and matching masks' if masks else ''}?"
                                        "\nAn undo file is saved in the folder."):
            return
        plan = list(self.plan)
        self.app.run_task("Renaming photos", lambda ctx: pt.apply_rename(plan, [masks] if masks else [], log=ctx.log),
                          on_done=lambda r: self.preview())

    def undo(self):
        d = self.get_folder()
        if not d:
            return
        undo = pt.latest_undo_file(d)
        if not undo:
            messagebox.showinfo(APP, "No undo file found in this folder.")
            return
        if messagebox.askyesno(APP, f"Undo the rename recorded in {undo.name}?"):
            self.app.run_task("Undoing rename", lambda ctx: pt.undo_rename(undo, log=ctx.log),
                              on_done=lambda r: self.preview())

    # ---------------------------------------------------------- blur
    def scan_blur(self):
        d = self.get_folder()
        if not d:
            return

        def job(ctx):
            return pt.blur_scores(d, progress=lambda i, n, name: ctx.progress(i, n, f"{i}/{n}  {name}"),
                                  cancelled=ctx.cancelled)

        def done(res):
            self.blur = res
            self.thresh.delete(0, "end")
            self.thresh.insert(0, f"{pt.suggest_threshold(res):.0f}")
            self.fill_blur()
        self.app.run_task("Checking sharpness", job, on_done=done)

    def flagged(self):
        try:
            th = float(self.thresh.get())
        except ValueError:
            th = pt.suggest_threshold(self.blur)
        return th, [p for p, s in self.blur if s is not None and s < th]

    def fill_blur(self):
        th, flagged = self.flagged()
        fs = set(flagged)
        self.b_table.clear()
        for p, s in sorted(self.blur, key=lambda x: (x[1] is None, x[1] or 0)):
            self.b_table.insert((p.name, "unreadable" if s is None else f"{s:.0f}", "probably blurry" if p in fs else ""),
                                tags=("bad",) if p in fs else ())
        self.b_table.show_empty("" if self.blur else "Scan a folder to rank photos by sharpness.")
        if self.blur:
            self.blur_info.configure(text=f"{len(flagged)} of {len(self.blur)} below {th:.0f}",
                                     text_color=C["danger"] if flagged else C["muted"])

    def move_blurry(self):
        if not self.blur:
            messagebox.showinfo(APP, "Run 'Scan sharpness' first.")
            return
        th, flagged = self.flagged()
        if not flagged:
            messagebox.showinfo(APP, "Nothing flagged.")
            return
        dest = Path(self.folder.get()) / "_blurry"
        if messagebox.askyesno(APP, f"Move {len(flagged)} photos to {dest}?\n(Nothing is deleted.)"):
            pt.move_files(flagged, dest, log=self.app.log)
            gone = set(flagged)
            self.blur = [(p, s) for p, s in self.blur if p not in gone]
            self.fill_blur()
