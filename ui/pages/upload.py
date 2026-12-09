import os
import threading
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox

from core.sketchfab_api import (FALLBACK_LICENSES, IMAGE_EXTS, SketchfabError, model_page_url, add_textures, find_upload_items, material_names,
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

        self.table = T.Table(self, ("Name", "Type", "Files", "Size", "Path"), (280, 70, 60, 90, 460), height=4,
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
        self.prefix = T.field(r, "Name prefix", 160, placeholder="e.g. Trebinje - ")
        self.tags = T.field(r, "Tags", 300, self.store.setting("upload_tags", ""),
                            placeholder="photogrammetry heritage montenegro")
        self.desc = T.field(r, "Description", 420, self.store.setting("upload_desc", ""))
        st = self.store.setting
        r = T.hrow(opt.body)
        self.comments = T.switch(r, "Allow comments", st("up_comments", True))
        self.inspect = T.switch(r, "Allow 3D inspection (textures, wireframe)", st("up_inspect", True))
        self.age = T.switch(r, "Age restricted (18+)", st("up_age", False))
        self.ai = T.switch(r, "Created with AI tools", st("up_ai", False))
        r = T.hrow(opt.body)
        import customtkinter as ctk
        box = ctk.CTkFrame(r, fg_color="transparent")
        box.pack(side="left", anchor="n", padx=(0, 14))
        T.muted(box, "Download", size=11).pack(anchor="w", pady=(0, 3))
        self.download = T.segmented(box, ["No", "Free", "Store"], st("up_download", "No"),
                                    command=lambda v: self._download_changed())
        self.license = T.option(r, "License (free download)", [l for l, _ in FALLBACK_LICENSES],
                                st("up_license", FALLBACK_LICENSES[0][0]), width=260)
        self._licenses = list(FALLBACK_LICENSES)
        self.password = T.field(r, "Password (Pro, private only)", 170, show="•")
        self.dl_note = T.muted(r, "", size=11, side="left", padx=(0, 0), pady=(24, 0))
        r = T.hrow(opt.body, pady=0)
        self.publish = T.switch(r, "Publish right away (uses credits)")
        self.private = T.switch(r, "Private (Pro)")
        T.primary(r, "Upload all", lambda: self.start(False), width=120, side="right")
        T.secondary(r, "Upload selected", lambda: self.start(True), width=140, side="right")
        T.secondary(r, "Preview 3D", self.preview, width=110, side="right")
        T.muted(opt.body, "Price, the promotional-content label and 3D scene settings can't be set through "
                          "Sketchfab's API - use Edit 3D settings / Edit properties on Models or Transfers after "
                          "upload.", size=11).pack(anchor="w", pady=(8, 0))
        self._download_changed()
        threading.Thread(target=self._load_licenses, daemon=True).start()

    def _load_licenses(self):
        try:
            from core.sketchfab_api import SketchfabClient
            c = SketchfabClient("")
            c.s.headers.pop("Authorization", None)       # public endpoint
            lic = c.licenses()
        except Exception:
            return
        if lic:
            self.app.q.put(("call", self._set_licenses, (lic,)))

    def _set_licenses(self, lic):
        self._licenses = lic
        cur = self.license.get()
        self.license.configure(values=[l for l, _ in lic])
        if cur not in [l for l, _ in lic]:
            self.license.set(lic[0][0])

    def _license_slug(self):
        return dict(self._licenses).get(self.license.get())

    def _download_changed(self):
        v = self.download.get()
        self.license.configure(state="normal" if v == "Free" else "disabled")
        self.dl_note.configure(text={
            "Free": "Free downloads need 3D inspection,\nso it's turned on.",
            "Store": "Price is set on each model page after\nupload (opened for you).",
        }.get(v, ""))
        if v == "Free":
            self.inspect.select()
            self.inspect.configure(state="disabled")
        else:
            self.inspect.configure(state="normal")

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
        tags = split_tags(self.tags.get())
        if self.ai.get() and "createdwithai" not in [t.lower() for t in tags]:
            tags.append("createdwithai")        # Sketchfab's official AI label is this tag
        dl = self.download.get()
        o = dict(prefix=self.prefix.get(), tags=tags, desc=self.desc.get().strip(),
                 publish=publish, private=bool(self.private.get()),
                 password=self.password.get() if self.private.get() else "",
                 comments=bool(self.comments.get()), inspect=bool(self.inspect.get()) or dl == "Free",
                 age=bool(self.age.get()), license=self._license_slug() if dl == "Free" else None,
                 store=dl == "Store")
        for k, v in (("up_comments", o["comments"]), ("up_inspect", bool(self.inspect.get())),
                     ("up_age", o["age"]), ("up_ai", bool(self.ai.get())), ("up_download", dl),
                     ("up_license", self.license.get())):
            self.store.set_setting(k, v)
        self.store.set_setting("upload_tags", self.tags.get())
        self.store.set_setting("upload_desc", self.desc.get())
        self.app.run_task(f"Uploading {len(items)} models", self.job, items, o)

    def job(self, ctx, items, o):
        c = self.app.client(ctx)
        tr = self.app.tracker
        names = [(o["prefix"] + it["name"]).strip() for it in items]
        eids = [tr.new("upload", n, c.token) for n in names]       # whole queue visible in Transfers
        ok = 0
        store_uids = []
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
                                   inspectable=o["inspect"], license_slug=o["license"], password=o["password"],
                                   progress=progress)
                    ctx.log(f"   uploaded → https://sketchfab.com/models/{uid} (processing - see Transfers)")
                    if uid:
                        try:
                            if c.apply_settings(uid, comments=o["comments"], age_restricted=o["age"]):
                                ctx.log("   comments / age restriction set")
                        except SketchfabError as e:
                            ctx.log(f"   couldn't set comments / age restriction: {e}")
                        if o["store"]:
                            store_uids.append(uid)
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
        if store_uids:
            ctx.log("Store: set the price under Edit Properties → Download → Store on each model page:")
            for uid in store_uids:
                ctx.log(f"   {model_page_url(uid)}")
            for uid in store_uids[:5]:
                webbrowser.open(model_page_url(uid))
