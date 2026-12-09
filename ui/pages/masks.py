import json
import os
import subprocess
import sys
import threading
from tkinter import messagebox

import customtkinter as ctk

from ui import theme as T
from ui.pages.base import Page
from ui.theme import C

MODELS = ["birefnet-general", "birefnet-general-lite", "birefnet-massive", "isnet-general-use", "u2net"]
NAMING = {
    "Postshot · masks/IMG_0001.png": "postshot",
    "Postshot · IMG_0001.mask.png": "postshot_suffix",
    "RealityScan · IMG_0001.jpg.mask.png": "realityscan",
}
HINTS = {
    "postshot": "Drop the masks folder onto Postshot's Image Masks list.",
    "postshot_suffix": "Put the masks next to the images, or drop them onto Image Masks.",
    "realityscan": "Tip: use the image folder as output - RealityScan links the masks on import.",
}


class MasksPage(Page):
    key = "masks"
    title = "Masks"
    subtitle = "Background masks with rembg / BiRefNet - white = object, black = background."
    icon = "masks"

    def build(self):
        from ui.shell import BASE_DIR, FROZEN
        self.worker = BASE_DIR / "core" / "mask_worker.py"

        c1 = T.Card(self, "Folders")
        c1.pack(fill="x")
        r = T.hrow(c1.body)
        self.mode = T.segmented(r, ["Masks to a folder", "Batch: photos + masks into a subfolder"],
                                self.store.setting("mask_mode", "Masks to a folder"),
                                command=lambda v: self._mode_changed())
        r = T.hrow(c1.body, pady=0)
        self.src = T.path_field(r, "Images", self.store.setting("mask_in", ""), width=400,
                                on_pick=lambda p: (self.store.set_setting("mask_in", p), self._mode_changed()))
        self.dst_box = ctk.CTkFrame(r, fg_color="transparent")
        self.dst_box.pack(side="left")
        self.dst = T.path_field(self.dst_box, "Masks output", self.store.setting("mask_out", ""), width=400,
                                on_pick=lambda p: self.store.set_setting("mask_out", p))
        self.batch_box = ctk.CTkFrame(c1.body, fg_color="transparent")
        self.subs = T.switch(self.batch_box, "Also every subfolder (one output per folder)",
                             self.store.setting("mask_subs", False))
        self.batch_note = T.muted(c1.body, "", 12, pady=(6, 0))

        c2 = T.Card(self, "Settings")
        c2.pack(fill="x", pady=12)
        r = T.hrow(c2.body)
        self.naming = T.option(r, "Naming", list(NAMING), self.store.setting("mask_naming2", list(NAMING)[0]),
                               width=290, command=lambda v: self.hint.configure(text=HINTS[NAMING[v]]))
        self.model = T.option(r, "Model", MODELS, self.store.setting("mask_model", MODELS[0]), width=200)
        self.thr = T.field(r, "Threshold", 90, "127")
        self.grow = T.field(r, "Grow (px)", 90, "5")
        self.hint = T.muted(c2.body, HINTS[NAMING[self.naming.get()]], 12, pady=(0, 8))
        r = T.hrow(c2.body, pady=0)
        self.gpu = T.switch(r, "Use GPU (CUDA)", on=True)
        self.skip = T.switch(r, "Skip existing masks", on=True)
        self.invert = T.switch(r, "Invert")

        c3 = T.Card(self, "Python environment",
                    "Masks run in your own Python install (the one with rembg + onnxruntime-gpu), so CUDA works "
                    "exactly like from the command line. pip-installed cuDNN DLLs are found automatically.")
        c3.pack(fill="x")
        r = T.hrow(c3.body, pady=0)
        default_py = self.store.setting("mask_python") or ("python" if FROZEN else sys.executable)
        self.py = T.path_field(r, "python.exe", default_py, width=420, file=True,
                               filetypes=[("python", "python*.exe"), ("All", "*")])
        box = ctk.CTkFrame(r, fg_color="transparent")
        box.pack(side="left", pady=(21, 0))
        T.secondary(box, "Check GPU", self.check, width=110)
        self.gpu_chip = ctk.CTkLabel(box, text="not checked", font=T.font(12), text_color=C["muted"],
                                     fg_color=C["card2"], corner_radius=6, height=26, padx=10)
        self.gpu_chip.pack(side="left", padx=(4, 0))

        r = T.hrow(self, pady=(14, 0))
        T.primary(r, "Generate masks", self.start, width=160, side="right")
        self._mode_changed()

    def batch(self):
        return self.mode.get().startswith("Batch")

    def _mode_changed(self):
        if self.batch():
            self.dst_box.pack_forget()
            self.batch_box.pack(fill="x", pady=(10, 0))
            self.batch_note.pack(anchor="w", pady=(6, 0))
            src = os.path.normpath(self.src.get().strip() or "Folder")
            name = os.path.basename(src)
            self.batch_note.configure(
                text=f"Output: {name}{os.sep}{name}{os.sep} with each photo copied next to its IMG_0001.jpg.mask.png "
                     "(RealityScan naming). Files with \"mask\" in the name are skipped.")
            self.naming.configure(state="disabled")
            self.hint.configure(text="Batch mode always uses RealityScan naming - drag the whole subfolder into "
                                     "RealityScan and the masks link automatically.")
        else:
            self.batch_box.pack_forget()
            self.batch_note.pack_forget()
            self.hint.configure(text=HINTS[NAMING[self.naming.get()]])
            self.dst_box.pack(side="left")
            self.naming.configure(state="normal")

    def _cmd(self, extra):
        py = self.py.get().strip() or "python"
        self.store.set_setting("mask_python", py)
        return [py, "-u", str(self.worker)] + extra

    def _spawn(self, cmd, title):
        app = self.app
        if app.busy():
            messagebox.showinfo("Sketchfab Tools", "Another task is still running.")
            return
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace", env=env, creationflags=flags)
        except FileNotFoundError:
            messagebox.showerror("Sketchfab Tools", f"Python not found: {cmd[0]}\nSet the full path to python.exe.")
            return
        app.mask_proc = proc
        app.cancel_btn.configure(state="normal", text_color=C["danger"])
        app.set_status(title + " …", "busy")
        app.progress.set(0)
        app.log(f"── {title}")
        q = app.q

        def reader():
            last, ok = "Finished", True
            for line in proc.stdout:
                line = line.rstrip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    if "%|" not in line:      # hide model-download progress bars
                        q.put(("log", line))
                    continue
                t = msg.get("type")
                if t == "check":
                    cuda = msg.get("cuda")
                    q.put(("call", self._set_chip, (cuda, msg.get("rembg") is True)))
                    q.put(("log", f"Python: {msg.get('python')}\nCUDA: {'yes' if cuda else 'no (CPU)'}   "
                                  f"providers: {', '.join(msg.get('available', []))}\n"
                                  f"rembg: {'ok' if msg.get('rembg') is True else msg.get('rembg')}"))
                    last = "GPU check: " + ("CUDA ready" if cuda else "CPU only")
                elif t == "start":
                    q.put(("log", f"{msg['total']} images · {msg['model']} · "
                                  f"{msg['using'][0].replace('ExecutionProvider', '')}"))
                elif t == "progress":
                    eta = ""
                    if msg.get("sec_per_img"):
                        rem = (msg["total"] - msg["i"]) * msg["sec_per_img"]
                        eta = f" · ~{int(rem // 60)}m {int(rem % 60):02d}s left"
                    q.put(("progress", msg["i"] / msg["total"], f"Masks {msg['i']}/{msg['total']}{eta}"))
                elif t == "log":
                    q.put(("log", msg.get("msg", "")))
                elif t == "fail":
                    q.put(("log", f"  failed: {msg['name']}: {msg['msg']}"))
                elif t == "done":
                    last = f"Masks done · {msg['done']}/{msg['total']} in {msg['seconds']}s"
                    q.put(("log", last))
                elif t == "error":
                    last, ok = "Mask generator error - see Activity", False
                    q.put(("log", "!! " + msg.get("msg", "")))
            code = proc.wait()
            if code not in (0, None) and ok:
                last, ok = f"Stopped (exit code {code})", False
            q.put(("mask_done", last, ok))
        threading.Thread(target=reader, daemon=True).start()

    def _set_chip(self, cuda, rembg_ok):
        if not rembg_ok:
            self.gpu_chip.configure(text="rembg missing", text_color=C["danger"])
        else:
            self.gpu_chip.configure(text="CUDA ready" if cuda else "CPU only",
                                    text_color=C["ok"] if cuda else C["warn"])

    def check(self):
        self._spawn(self._cmd(["--check"] + ([] if self.gpu.get() else ["--cpu"])), "Checking GPU")

    def start(self):
        src, dst = self.src.get().strip(), self.dst.get().strip()
        if not os.path.isdir(src):
            messagebox.showwarning("Sketchfab Tools", "Pick the image folder.")
            return
        batch = self.batch()
        if not dst and not batch:
            messagebox.showwarning("Sketchfab Tools", "Pick an output folder for the masks.")
            return
        for k, v in (("mask_in", src), ("mask_out", dst), ("mask_naming2", self.naming.get()),
                     ("mask_model", self.model.get()), ("mask_mode", self.mode.get()),
                     ("mask_subs", bool(self.subs.get()))):
            self.store.set_setting(k, v)

        def num(e, d):
            try:
                return str(int(e.get()))
            except ValueError:
                return str(d)
        args = ["--input", src] + (["--pack"] + (["--subfolders"] if self.subs.get() else []) if batch
                                   else ["--output", dst]) + ["--model", self.model.get(), "--threshold", num(self.thr, 127),
                "--dilate", num(self.grow, 5), "--naming", NAMING[self.naming.get()]]
        if self.invert.get():
            args.append("--invert")
        if self.skip.get():
            args.append("--skip-existing")
        if not self.gpu.get():
            args.append("--cpu")
        self._spawn(self._cmd(args), "Generating masks")
