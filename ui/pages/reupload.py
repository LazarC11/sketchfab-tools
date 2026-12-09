"""Reupload: replace mesh and/or textures of models that are already on Sketchfab.

Keeps URL, views, likes and 3D settings (per material name). Drafts stay drafts.
Single model: select it, pick the new file. Batch: pick a folder, files are matched to models by name."""

import os
import re
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core.local_server import PREVIEW_TYPES
from core.sketchfab_api import (IMAGE_EXTS, MODEL_EXTS, SketchfabError, add_textures, find_upload_items, is_draft,
                                material_names, obj_bundle_files, plan_limit_mb, prepare_upload_file, total_size)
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
        T.secondary(r, "Files…", self.pick_file, width=80)
        T.secondary(r, "Folder…", self.pick_folder, width=90)
        self.mode = T.segmented(r, ["Each model file", "Each subfolder"], command=lambda v: self.rescan())
        hint = (f"Matching against the {len(self.scope)} selected model(s)." if self.scope else
                "Matching against all models on the account by name.")
        if len(self.scope) == 1:
            hint = f"A single model file replaces '{self.scope[0].get('name')}' whatever its name."
        hint += "  Files…: Ctrl-click the model and its texture(s) together - they're zipped into one upload."
        self.hint = T.muted(src.body, hint, 11, pady=(8, 0))

        self.table = T.Table(wrap, ("New file", "Replaces", "Status", "Materials", "Size", "Note"),
                             (210, 210, 80, 180, 70, 280), height=10, stretch_col=5)
        self.table.pack(fill="both", expand=True, pady=12)
        self.table.show_empty("Pick the new file (single model) or a folder (batch).")
        self.table.tree.bind("<Double-1>", lambda e: self.preview())
        self.table.tree.bind("<<TreeviewSelect>>", lambda e: self.update_button())
        self.table.tree.bind("<Delete>", lambda e: self.remove_selected())

        r = T.hrow(wrap, pady=0)
        T.secondary(r, "Add textures…", self.add_textures_to_selected, width=120)
        T.danger(r, "Remove", self.remove_selected, width=80)
        self.go = T.primary(r, "Reupload", self.start, width=140, side="right")
        T.ghost(r, "Cancel", win.destroy, width=80, side="right")
        T.secondary(r, "Preview 3D", self.preview, width=110, side="right")
        self.update_button()

    # ---------------------------------------------------------- sources
    def pick_file(self):
        models = " ".join(f"*{e}" for e in sorted(MODEL_EXTS))
        images = " ".join(f"*{e}" for e in sorted(IMAGE_EXTS))
        files = filedialog.askopenfilenames(parent=self.win, title="New model file (+ textures)",
                                            filetypes=[("Model + textures", f"{models} {images}"),
                                                       ("3D models", models), ("Textures", images), ("All", "*")],
                                            initialdir=self.store.setting("reupload_dir") or None)
        if not files:
            return
        self.store.set_setting("reupload_dir", os.path.dirname(files[0]))
        self._set_path(files[0] if len(files) == 1 else os.path.dirname(files[0]))
        items = self.items_from_selection(files)
        if items:
            self.set_items(items)

    def items_from_selection(self, files):
        models = [Path(f) for f in files if Path(f).suffix.lower() in MODEL_EXTS]
        images = [Path(f) for f in files if Path(f).suffix.lower() in IMAGE_EXTS]
        if not models:
            messagebox.showinfo(APP, "Sketchfab needs the model file in every reupload, even when only the "
                                     "texture changed.\n\nSelect the model (OBJ/FBX/GLB…) together with the "
                                     "texture(s) - Ctrl-click both.", parent=self.win)
            return []
        items = [item_for_file(m) for m in models]
        self._pending_tex = {}
        if len(items) == 1:
            self._pending_tex[0] = images
        else:   # several models: each texture goes to the model whose name it starts with
            left = []
            for img in images:
                key = re.sub(r"[^a-z0-9]", "", img.stem.lower())
                idx = next((i for i, it in sorted(enumerate(items), key=lambda x: -len(Path(x[1]["path"]).stem))
                            if key.startswith(re.sub(r"[^a-z0-9]", "", Path(it["path"]).stem.lower()))), None)
                if idx is None:
                    left.append(img.name)
                else:
                    self._pending_tex.setdefault(idx, []).append(img)
            if left:
                messagebox.showinfo(APP, "These textures don't start with a model's name, so they weren't added "
                                         "(use Add textures… on a row):\n\n" + "\n".join(left[:10]),
                                    parent=self.win)
        return items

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
        self._pending_tex = {}
        if os.path.isdir(p):
            mode = "subfolders" if self.mode.get() == "Each subfolder" else "files"
            self.set_items(find_upload_items(p, mode))
        elif os.path.isfile(p):
            self.set_items(self.items_from_selection([p]))

    # ---------------------------------------------------------- rows
    def set_items(self, items):
        candidates = self.scope or self.app.models
        self.rows = []
        for i, it in enumerate(items):
            m = self.scope[0] if (len(self.scope) == 1 and len(items) == 1) else match_model(it, candidates)
            row = {"item": it, "model": m, "notes": []}
            tex = getattr(self, "_pending_tex", {}).get(i)
            if tex:
                row["notes"] += add_textures(it, tex)
            self.rows.append(row)
        self._pending_tex = {}
        self.refresh()

    def selected_rows(self):
        sel = [int(i) for i in self.table.tree.selection()]
        if not sel and len(self.rows) == 1:
            sel = [0]
        return sel

    def add_textures_to_selected(self):
        sel = self.selected_rows()
        if not sel:
            messagebox.showinfo(APP, "Select the row(s) to add textures to.", parent=self.win)
            return
        images = " ".join(f"*{e}" for e in sorted(IMAGE_EXTS))
        files = filedialog.askopenfilenames(parent=self.win, title="Textures to include",
                                            filetypes=[("Textures", images), ("All", "*")],
                                            initialdir=self.store.setting("reupload_dir") or None)
        if not files:
            return
        for i in sel:
            self.rows[i]["notes"] += add_textures(self.rows[i]["item"], files)
        self.refresh(keep=sel)

    def remove_selected(self):
        sel = set(int(i) for i in self.table.tree.selection())
        if not sel:
            return
        self.rows = [r for i, r in enumerate(self.rows) if i not in sel]
        self.refresh()

    def refresh(self, keep=()):
        limit = plan_limit_mb(self.app.current_plan())
        t = self.table
        t.clear()
        for i, row in enumerate(self.rows):
            it, m = row["item"], row["model"]
            warn = []
            mats = material_names(it)
            if m:
                old = self.store.manifest(m["uid"])
                if old and mats is not None and old.get("materials") is not None and set(old["materials"]) != set(mats):
                    gone = sorted(set(old["materials"]) - set(mats))
                    warn.append("material names changed" + (f" ({', '.join(gone[:3])} gone)" if gone else "")
                                + " - their 3D settings reset")
                if it["kind"] == "obj" and not any(Path(f).suffix.lower() == ".mtl" for f in it["files"]):
                    warn.append("no MTL found - add a texture so one is created")
            if limit and total_size(it) / 1048576 > limit:
                warn.append(f"over your plan's {limit} MB limit")
            row["warn"] = warn
            ntex = sum(1 for f in it["files"] if Path(f).suffix.lower() in IMAGE_EXTS)
            parts = (["no matching model - skipped"] if not m else []) + warn + row["notes"]
            t.insert((Path(it["path"]).name + (f"  + {ntex} tex" if ntex else ""), m.get("name") if m else "-",
                      ("Draft" if is_draft(m) else "Published") if m else "",
                      ", ".join(mats) if mats else ("?" if mats is None else "none"),
                      f"{total_size(it) / 1048576:.0f} MB", "; ".join(parts) or "ok"), iid=str(i),
                     tags=("dim",) if not m else (("bad",) if warn else ("good",)))
        if keep:
            t.tree.selection_set([str(i) for i in keep if i < len(self.rows)])
        t.show_empty("" if self.rows else "Pick the new file(s) or a folder.")
        self.update_button()

    def chosen(self):
        sel = [int(i) for i in self.table.tree.selection()]
        rows = [self.rows[i] for i in sel] if sel else self.rows
        return [(r["item"], r["model"]) for r in rows if r["model"]]

    def update_button(self):
        n = len(self.chosen())
        self.go.configure(text=f"Reupload {n}" if n else "Reupload", state="normal" if n else "disabled",
                          fg_color=C["accent"] if n else C["card2"])

    def preview(self):
        sel = self.selected_rows()
        if not sel:
            messagebox.showinfo(APP, "Select a row to preview.", parent=self.win)
            return
        it = self.rows[sel[0]]["item"]
        files = [f for f in it["files"] if Path(f).suffix.lower() in PREVIEW_TYPES]
        if not files:
            messagebox.showinfo(APP, "Nothing previewable in this item (OBJ/GLB/GLTF/FBX/STL/PLY).", parent=self.win)
            return
        if it.get("mtl_override"):
            self.app.viewer.show_local(str(files[0]), f"{it['name']} (new version)", item=it)
        else:
            self.app.viewer.show_local(str(files[0]), f"{it['name']} (new version)")

    # ---------------------------------------------------------- run
    def start(self):
        pairs = self.chosen()
        if not pairs:
            return
        warned = sum(1 for r in self.rows if r["model"] and r.get("warn") and (r["item"], r["model"]) in pairs)
        drafts = sum(1 for _, m in pairs if is_draft(m))
        msg = (f"Reupload {len(pairs)} model(s)?\n\n"
               f"• {len(pairs) - drafts} published, {drafts} draft(s) - drafts stay drafts\n"
               "• The new version replaces the current one right away; URL, views, likes and 3D settings stay\n"
               "• Check camera and annotations afterwards if orientation or scale changed")
        if warned:
            msg += f"\n\n{warned} row(s) have warnings - see the Note column."
        if not messagebox.askyesno(APP, msg, parent=self.win, icon="warning" if warned else "question"):
            return
        self.win.destroy()
        self.app.run_task(f"Reuploading {len(pairs)} model(s)", self.job, pairs)

    def job(self, ctx, pairs):
        c = self.app.client(ctx)
        tr = self.app.tracker
        eids = [tr.new("reupload", m.get("name"), c.token, uid=m["uid"]) for _, m in pairs]
        ok = 0
        try:
            for i, ((it, m), eid) in enumerate(zip(pairs, eids), 1):
                name, uid = m.get("name"), m["uid"]
                tr.update(eid, phase="packing")
                ctx.progress(i - 1, len(pairs), f"Packing {name}")
                path, temp = prepare_upload_file(it)
                try:
                    ctx.log(f"[{i}/{len(pairs)}] reuploading {name} ← {Path(it['path']).name} "
                            f"({os.path.getsize(path) / 1048576:.1f} MB)")
                    track = tr.upload_progress(eid)

                    def progress(sent, total, i=i, name=name, track=track):
                        track(sent, total)
                        ctx.progress(i - 1 + sent / max(total, 1), len(pairs),
                                     f"Uploading {name} · {sent * 100 // max(total, 1)}%")
                    c.reupload(uid, path, keep_draft=bool(is_draft(m)), progress=progress)
                    ctx.ui(self.store.save_manifest, uid, material_names(it), it["files"])
                    tr.watch(eid, uid)
                    ctx.log("   uploaded - Sketchfab is processing it (see Transfers)")
                    ok += 1
                except SketchfabError as e:
                    tr.update(eid, phase="failed", error=f"{e} {e.body}"[:300])
                    ctx.log(f"   FAILED: {e} {e.body}")
                    if e.status in (402, 403):
                        ctx.log("   Stopping: looks like an account/plan limit.")
                        for later in eids[i:]:
                            tr.update(later, phase="cancelled")
                        break
                finally:
                    if temp:
                        try:
                            os.remove(path)
                        except OSError:
                            pass
        except BaseException:
            for eid in eids:
                if (tr.get(eid) or {}).get("phase") in ("queued", "packing", "uploading"):
                    tr.update(eid, phase="cancelled")
            raise
        ctx.log(f"Sent {ok}/{len(pairs)} reupload(s); processing continues in the background (Transfers).")
