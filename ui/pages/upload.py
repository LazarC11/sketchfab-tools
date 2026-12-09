import os
from pathlib import Path
from tkinter import filedialog, messagebox

from core.sketchfab_api import (IMAGE_EXTS, SketchfabError, add_textures, find_upload_items, material_names,
                                plan_limit_mb, prepare_upload_file, total_size)
from ui import theme as T
from ui.pages.base import Page
from ui.pages.models import split_tags


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


class UploadPage(Page):
    key = "upload"
    title = "Upload"
    subtitle = "Batch-upload a folder. OBJs are zipped with their MTL and textures automatically."
    icon = "upload"

    def build(self):
        self.items = []
        src = T.Card(self, "Source")
        src.pack(fill="x")
        r = T.hrow(src.body, pady=0)
        self.folder = T.path_field(r, "Folder", self.store.setting("upload_dir", ""), width=460,
                                   on_pick=lambda p: self.scan())
        import customtkinter as ctk
        box = ctk.CTkFrame(r, fg_color="transparent")
        box.pack(side="left", pady=(21, 0))
        self.mode = T.segmented(box, ["Each model file", "Each subfolder"],
                                self.store.setting("upload_mode", "Each model file"), command=lambda v: self.scan())
        T.secondary(box, "Scan", self.scan, width=80)

        self.table = T.Table(self, ("Name", "Type", "Files", "Size", "Path"), (280, 70, 60, 90, 460), height=8,
                             stretch_col=4)
        self.table.pack(fill="both", expand=True, pady=12)
        self.table.show_empty("Pick a folder to see what will be uploaded. Double-click a model to preview it in 3D.")
        self.table.tree.bind("<Double-1>", lambda e: self.preview())
        self.table.tree.bind("<Delete>", lambda e: self.remove_selected())
        r = T.hrow(self, pady=(0, 12))
        T.secondary(r, "Add textures…", self.add_textures_to_selected, width=120)
        T.danger(r, "Remove from list", self.remove_selected, width=140)
        T.ghost(r, "Rescan folder", self.scan, width=120)
        self.list_info = T.muted(r, "", side="left", padx=(8, 0))

        opt = T.Card(self, "Upload options")
        opt.pack(fill="x")
        r = T.hrow(opt.body)
        self.prefix = T.field(r, "Name prefix", 200, placeholder="e.g. Trebinje - ")
        self.tags = T.field(r, "Tags", 380, self.store.setting("upload_tags", ""),
                            placeholder="photogrammetry heritage montenegro")
        r = T.hrow(opt.body)
        self.desc = T.field(r, "Description", 594, self.store.setting("upload_desc", ""))
        r = T.hrow(opt.body, pady=0)
        self.publish = T.switch(r, "Publish right away (uses credits)")
        self.private = T.switch(r, "Private (Pro)")
        T.primary(r, "Upload all", lambda: self.start(False), width=120, side="right")
        T.secondary(r, "Upload selected", lambda: self.start(True), width=140, side="right")
        T.secondary(r, "Preview 3D", self.preview, width=110, side="right")

    def preview(self):
        from core.local_server import PREVIEW_TYPES
        sel = self.table.tree.selection()
        if not sel:
            messagebox.showinfo("Sketchfab Tools", "Select a model in the list first.")
            return
        it = self.items[int(sel[0])]
        if it["kind"] == "folder":
            files = sorted((f for f in it["files"] if f.suffix.lower() in PREVIEW_TYPES),
                           key=lambda f: [".glb", ".gltf", ".obj", ".fbx", ".ply", ".stl"].index(f.suffix.lower()))
            if not files:
                messagebox.showinfo("Sketchfab Tools", "No previewable model file (OBJ/GLB/GLTF/FBX/STL/PLY) here.")
                return
            path = files[0]
        else:
            path = it["path"]
        self.app.viewer.show_local(str(path), it["name"], item=it if it.get("mtl_override") else None)

    def scan(self):
        folder = self.folder.get().strip()
        if not os.path.isdir(folder):
            messagebox.showwarning("Sketchfab Tools", "Pick a folder first.")
            return
        self.store.set_setting("upload_dir", folder)
        self.store.set_setting("upload_mode", self.mode.get())
        self.items = find_upload_items(folder, "subfolders" if self.mode.get() == "Each subfolder" else "files")
        self.fill()
        self.app.log(f"Found {len(self.items)} model(s) in {folder}")

    def fill(self, keep=()):
        self.table.clear()
        for i, it in enumerate(self.items):
            ntex = sum(1 for f in it["files"] if Path(f).suffix.lower() in IMAGE_EXTS)
            note = "; ".join(it.get("notes", []))
            self.table.insert((it["name"], it["kind"] + (f" + {ntex} tex" if ntex else ""), len(it["files"]),
                               human_size(total_size(it)), note or str(it["path"])), iid=str(i))
        if keep:
            self.table.tree.selection_set([str(i) for i in keep if i < len(self.items)])
        self.table.show_empty("" if self.items else "Nothing to upload. Rescan the folder or try 'Each subfolder'.")
        self.list_info.configure(text=f"{len(self.items)} in the list" if self.items else "")

    def remove_selected(self):
        sel = {int(i) for i in self.table.tree.selection()}
        if not sel:
            messagebox.showinfo("Sketchfab Tools", "Select the models to take off the list (nothing is deleted "
                                                   "from disk).")
            return
        self.items = [it for i, it in enumerate(self.items) if i not in sel]
        self.fill()

    def add_textures_to_selected(self):
        sel = [int(i) for i in self.table.tree.selection()] or ([0] if len(self.items) == 1 else [])
        if not sel:
            messagebox.showinfo("Sketchfab Tools", "Select the model(s) to add textures to.")
            return
        images = " ".join(f"*{e}" for e in sorted(IMAGE_EXTS))
        files = filedialog.askopenfilenames(title="Textures to include", filetypes=[("Textures", images),
                                                                                    ("All", "*")])
        if not files:
            return
        for i in sel:
            self.items[i].setdefault("notes", []).extend(add_textures(self.items[i], files))
        self.fill(keep=sel)

    def start(self, only_selected):
        if not self.items:
            self.scan()
        items = ([self.items[int(i)] for i in self.table.tree.selection()] if only_selected else list(self.items))
        if not items:
            messagebox.showinfo("Sketchfab Tools", "Nothing selected." if only_selected else "Nothing to upload.")
            return
        limit = plan_limit_mb(self.app.current_plan())
        if limit:
            big = [it["name"] for it in items if total_size(it) / 1048576 > limit]
            if big and not messagebox.askyesno("Sketchfab Tools", f"{len(big)} model(s) are over your plan's {limit} MB "
                                               f"upload limit and will probably be refused:\n\n" + "\n".join(big[:8]) +
                                               "\n\nContinue anyway?"):
                return
        publish = bool(self.publish.get())
        if publish and not messagebox.askyesno("Sketchfab Tools", f"Upload and PUBLISH {len(items)} model(s)? "
                                                                  "Each view-only model uses a credit."):
            return
        o = dict(prefix=self.prefix.get(), tags=split_tags(self.tags.get()), desc=self.desc.get().strip(),
                 publish=publish, private=bool(self.private.get()))
        self.store.set_setting("upload_tags", self.tags.get())
        self.store.set_setting("upload_desc", self.desc.get())
        self.app.run_task(f"Uploading {len(items)} models", self.job, items, o)

    def job(self, ctx, items, o):
        c = self.app.client(ctx)
        tr = self.app.tracker
        names = [(o["prefix"] + it["name"]).strip() for it in items]
        eids = [tr.new("upload", n, c.token) for n in names]       # whole queue visible in Transfers
        ok = 0
        try:
            for i, (it, name, eid) in enumerate(zip(items, names, eids), 1):
                tr.update(eid, phase="packing")
                ctx.progress(i - 1, len(items), f"Packing {name}")
                path, temp = prepare_upload_file(it)
                try:
                    ctx.log(f"[{i}/{len(items)}] uploading {name} ({human_size(os.path.getsize(path))}) …")
                    track = tr.upload_progress(eid)

                    def progress(sent, total, i=i, name=name, track=track):
                        track(sent, total)
                        ctx.progress(i - 1 + sent / max(total, 1), len(items),
                                     f"Uploading {name} · {sent * 100 // max(total, 1)}%")
                    uid = c.upload(path, name, o["desc"], o["tags"], publish=o["publish"], private=o["private"],
                                   progress=progress)
                    ctx.log(f"   uploaded → https://sketchfab.com/models/{uid} (processing - see Transfers)")
                    if uid:
                        ctx.ui(self.store.save_manifest, uid, material_names(it), it["files"])
                        tr.watch(eid, uid)
                    else:
                        tr.update(eid, phase="failed", error="Sketchfab didn't return the new model's id")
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
        ctx.log(f"Uploaded {ok}/{len(items)} model(s).")
