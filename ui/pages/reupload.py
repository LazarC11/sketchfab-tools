"""Reupload: replace mesh and/or textures of models that are already on Sketchfab.

Keeps URL, views, likes and 3D settings (per material name). Drafts stay drafts.
Single model: select it, pick the new file. Batch: pick a folder, files are matched to models by name."""

import os
import re
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.local_server import PREVIEW_TYPES
from core.sketchfab_api import (MODEL_EXTS, SketchfabError, find_upload_items, is_draft, material_names,
                                obj_bundle_files, plan_limit_mb, prepare_upload_file, total_size)
from ui import theme as T
from ui.theme import C

APP = "Sketchfab Tools"


def norm(s):
    return re.sub(r"[\s_\-.]+", " ", (s or "").lower()).strip()


def item_for_file(path):
    p = Path(path)
    if p.suffix.lower() == ".obj":
        return {"name": p.stem, "kind": "obj", "path": p, "files": obj_bundle_files(p)}
    return {"name": p.stem, "kind": p.suffix.lower().lstrip("."), "path": p, "files": [p]}


def match_model(item, candidates):
    n = norm(item["name"])
    exact = [m for m in candidates if norm(m.get("name")) == n]
    if len(exact) == 1:
        return exact[0]
    loose = [m for m in candidates if n and (n in norm(m.get("name")) or norm(m.get("name")) in n)]
    return loose[0] if len(loose) == 1 else None


class ReuploadDialog:
    def __init__(self, page):
        self.page = page
        self.app = page.app
        self.store = page.store
        self.scope = page.selected(need=False)
        self.rows = []                                   # (item, model or None, warnings)
        win = self.win = page._dialog("Reupload", "1080x700")
        wrap = ctk.CTkFrame(win, fg_color="transparent")
        wrap.pack(fill="both", expand=True, padx=20, pady=18)
        ctk.CTkLabel(wrap, text="Reupload", font=T.font(20, "bold")).pack(anchor="w")
        T.muted(wrap, "Replaces the mesh and/or textures. URL, views, likes and 3D settings stay (settings are kept "
                      "per material name). Drafts stay drafts. Reuploads don't use credits.", pady=(2, 12))

        src = T.Card(wrap)
        src.pack(fill="x")
        r = T.hrow(src.body, pady=0)
        self.path = ctk.CTkEntry(r, width=470, height=34, corner_radius=6, border_width=0, fg_color=C["card2"],
                                 font=T.font(13), placeholder_text="New file or folder")
        self.path.pack(side="left", padx=(0, 8))
        T.secondary(r, "File…", self.pick_file, width=80)
        T.secondary(r, "Folder…", self.pick_folder, width=90)
        self.mode = T.segmented(r, ["Each model file", "Each subfolder"], command=lambda v: self.rescan())
        hint = (f"Matching against the {len(self.scope)} selected model(s)." if self.scope else
                "Matching against all models on the account by name.")
        if len(self.scope) == 1:
            hint = f"A single file replaces '{self.scope[0].get('name')}' whatever its name."
        self.hint = T.muted(src.body, hint, 11, pady=(8, 0))

        self.table = T.Table(wrap, ("New file", "Replaces", "Status", "Materials", "Size", "Note"),
                             (210, 210, 80, 180, 70, 280), height=10, stretch_col=5)
        self.table.pack(fill="both", expand=True, pady=12)
        self.table.show_empty("Pick the new file (single model) or a folder (batch).")
        self.table.tree.bind("<Double-1>", lambda e: self.preview())
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self.update_button())

        r = T.hrow(wrap, pady=0)
        self.wait = T.switch(r, "Wait for processing and refresh thumbnails", on=True)
        self.go = T.primary(r, "Reupload", self.start, width=140, side="right")
        T.ghost(r, "Cancel", win.destroy, width=80, side="right")
        T.secondary(r, "Preview 3D", self.preview, width=110, side="right")
        self.update_button()

    # ---------------------------------------------------------- sources
    def pick_file(self):
        exts = " ".join(f"*{e}" for e in sorted(MODEL_EXTS))
        f = filedialog.askopenfilename(parent=self.win, title="New model file",
                                       filetypes=[("3D models", exts), ("All", "*")],
                                       initialdir=self.store.setting("reupload_dir") or None)
        if f:
            self.store.set_setting("reupload_dir", os.path.dirname(f))
            self._set_path(f)
            self.build_rows([item_for_file(f)])

    def pick_folder(self):
        d = filedialog.askdirectory(parent=self.win, title="Folder with the new versions",
                                    initialdir=self.store.setting("reupload_dir") or None)
        if d:
            self.store.set_setting("reupload_dir", d)
            self._set_path(d)
            self.rescan()

    def _set_path(self, p):
        self.path.delete(0, "end")
        self.path.insert(0, os.path.normpath(p))

    def rescan(self):
        p = self.path.get().strip()
        if os.path.isdir(p):
            mode = "subfolders" if self.mode.get() == "Each subfolder" else "files"
            self.build_rows(find_upload_items(p, mode))
        elif os.path.isfile(p):
            self.build_rows([item_for_file(p)])

    # ---------------------------------------------------------- matching + checks
    def build_rows(self, items):
        candidates = self.scope or self.app.models
        limit = plan_limit_mb(self.app.current_plan())
        self.rows = []
        for it in items:
            m = self.scope[0] if (len(self.scope) == 1 and len(items) == 1) else match_model(it, candidates)
            warn = []
            mats = material_names(it)
            if m:
                old = self.store.manifest(m["uid"])
                if old and mats is not None and old.get("materials") is not None and set(old["materials"]) != set(mats):
                    gone = sorted(set(old["materials"]) - set(mats))
                    warn.append("material names changed" + (f" ({', '.join(gone[:3])} gone)" if gone else "")
                                + " - their 3D settings reset")
                if it["kind"] == "obj" and not any(Path(f).suffix.lower() == ".mtl" for f in it["files"]):
                    warn.append("no MTL found - textures won't be linked")
            size_mb = total_size(it) / 1048576
            if limit and size_mb > limit:
                warn.append(f"over your plan's {limit} MB limit")
            self.rows.append((it, m, warn))

        t = self.table
        t.clear()
        for i, (it, m, warn) in enumerate(self.rows):
            mats = material_names(it)
            note = "no matching model - skipped" if not m else ("; ".join(warn) if warn else "ok")
            t.insert((Path(it["path"]).name, m.get("name") if m else "-",
                      ("Draft" if is_draft(m) else "Published") if m else "",
                      ", ".join(mats) if mats else ("?" if mats is None else "none"),
                      f"{total_size(it) / 1048576:.0f} MB", note), iid=str(i),
                     tags=("dim",) if not m else (("bad",) if warn else ("good",)))
        t.show_empty("" if self.rows else "No model files found there.")
        self.update_button()

    def chosen(self):
        sel = [int(i) for i in self.table.tree.selection()]
        rows = [self.rows[i] for i in sel] if sel else self.rows
        return [(it, m) for it, m, _ in rows if m]

    def update_button(self):
        n = len(self.chosen())
        self.go.configure(text=f"Reupload {n}" if n else "Reupload", state="normal" if n else "disabled",
                          fg_color=C["accent"] if n else C["card2"])

    def preview(self):
        sel = self.table.tree.selection()
        if not sel:
            if len(self.rows) == 1:
                sel = ["0"]
            else:
                messagebox.showinfo(APP, "Select a row to preview.", parent=self.win)
                return
        it = self.rows[int(sel[0])][0]
        files = [f for f in it["files"] if Path(f).suffix.lower() in PREVIEW_TYPES]
        if not files:
            messagebox.showinfo(APP, "Nothing previewable in this item (OBJ/GLB/GLTF/FBX/STL/PLY).", parent=self.win)
            return
        self.app.viewer.show_local(str(files[0]), f"{it['name']} (new version)")

    # ---------------------------------------------------------- run
    def start(self):
        pairs = self.chosen()
        if not pairs:
            return
        warned = sum(1 for it, m, w in self.rows if m and w and (it, m) in pairs)
        drafts = sum(1 for _, m in pairs if is_draft(m))
        msg = (f"Reupload {len(pairs)} model(s)?\n\n"
               f"• {len(pairs) - drafts} published, {drafts} draft(s) - drafts stay drafts\n"
               "• Current files are replaced; URL, views, likes and 3D settings stay\n"
               "• Check camera and annotations afterwards if orientation or scale changed")
        if warned:
            msg += f"\n\n{warned} row(s) have warnings - see the Note column."
        if not messagebox.askyesno(APP, msg, parent=self.win, icon="warning" if warned else "question"):
            return
        wait = bool(self.wait.get())
        self.win.destroy()
        self.app.run_task(f"Reuploading {len(pairs)} model(s)", self.job, pairs, wait,
                          on_done=lambda r: self.page.fill())

    def job(self, ctx, pairs, wait):
        c = self.app.client(ctx)
        ok = 0
        for i, (it, m) in enumerate(pairs, 1):
            name, uid = m.get("name"), m["uid"]
            ctx.progress(i - 1, len(pairs), f"Packing {name}")
            path, temp = prepare_upload_file(it)
            try:
                ctx.log(f"[{i}/{len(pairs)}] reuploading {name} ← {Path(it['path']).name} "
                        f"({os.path.getsize(path) / 1048576:.1f} MB)")
                ctx.progress(i - 0.6, len(pairs), f"Uploading {name}")
                c.reupload(uid, path, keep_draft=bool(is_draft(m)))
                ctx.ui(self.store.save_manifest, uid, material_names(it), it["files"])
                ok += 1
                if wait:
                    ctx.progress(i - 0.3, len(pairs), f"Processing {name}")
                    state = c.wait_processing(uid)
                    ctx.log(f"   processing: {state}")
                    detail = c.model(uid)
                    keep = {k: detail[k] for k in ("thumbnails", "faceCount", "vertexCount", "publishedAt")
                            if k in detail}
                    ctx.ui(self.page.update_local, uid, **keep)
                ctx.log(f"   done → {m.get('viewerUrl') or 'https://sketchfab.com/models/' + uid}")
            except SketchfabError as e:
                ctx.log(f"   FAILED: {e} {e.body}")
                if e.status in (402, 403):
                    ctx.log("   Stopping: looks like an account/plan limit.")
                    break
            finally:
                if temp:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
        ctx.log(f"Reuploaded {ok}/{len(pairs)} model(s).")
