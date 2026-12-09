"""Opens / drives the single 3D viewer window from the main app."""

import os
import subprocess
import sys
from tkinter import messagebox

from core.accounts import config_dir
from core.local_server import PREVIEW_TYPES, LocalServer
from core.sketchfab_api import is_draft


def sketchfab_view_url(model):
    """Published models: clean embed viewer. Drafts can't be embedded, so they open the
    model page (works once you're logged in to Sketchfab in the viewer window)."""
    uid = model["uid"]
    if is_draft(model):
        return model.get("viewerUrl") or f"https://sketchfab.com/3d-models/{uid}"
    return (f"https://sketchfab.com/models/{uid}/embed?autostart=1&ui_theme=dark&dnt=1"
            "&ui_infos=0&ui_watermark_link=0")


class ViewerManager:
    def __init__(self, app, base_dir, frozen):
        self.app = app
        self.base_dir = base_dir
        self.frozen = frozen
        self.server = None
        self.proc = None

    def _server(self):
        if not self.server:
            self.server = LocalServer(self.base_dir / "ui" / "viewer").start()
            self.server.on_report = lambda d: self.app.q.put(("call", self._preview_report, (d,)))
        return self.server

    def _preview_report(self, d):
        if d.get("loaded"):
            t = d.get("tris", 0)
            tris = f"{t / 1e6:.2f} M" if t >= 1e6 else f"{t / 1e3:.1f} k"
            self.app.log(f"Preview loaded: {d.get('name')} · {tris} triangles"
                         + ("" if d.get("textured") else " · no texture found"))
        elif d.get("error"):
            self.app.log(f"Preview of {d.get('name')} failed: {d['error']}")
            self.app.toggle_log(True)

    def is_open(self):
        """Process alive AND the window is still polling us (a window polls every 0.4 s)."""
        if self.proc is None or self.proc.poll() is not None:
            return False
        import time
        started = getattr(self, "_started_at", 0)
        if time.time() - started < 20:          # still starting up (the exe unpacks first)
            return True
        if time.time() - self._server().last_poll > 3:
            self.app.log("3D viewer stopped responding - restarting it.")
            try:
                self.proc.kill()
            except Exception:
                pass
            return False
        return True

    def _spawn(self):
        try:
            import webview  # noqa: F401  (only checks it's installed when running from source)
        except ImportError:
            if not self.frozen:
                messagebox.showerror("Sketchfab Tools", "The 3D viewer needs pywebview:\n\npip install pywebview")
                return False
        storage = str(config_dir() / "viewer_profile")
        args = ["--viewer", "--control", self._server().base, "--storage", storage]
        cmd = [sys.executable] + args if self.frozen else [sys.executable, str(self.base_dir / "app.py")] + args
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        self.log_path = config_dir() / "viewer.log"
        self._logf = open(self.log_path, "w", encoding="utf-8", errors="replace")
        try:
            self.proc = subprocess.Popen(cmd, creationflags=flags, cwd=str(self.base_dir), stdout=self._logf,
                                         stderr=subprocess.STDOUT)
        except OSError as e:
            messagebox.showerror("Sketchfab Tools", f"Couldn't start the 3D viewer: {e}")
            return False
        import time
        self._started_at = time.time()
        self.app.after(5000, self._check_started)
        return True

    def _check_started(self):
        """If the viewer process died right away, say why instead of failing silently."""
        if self.proc is None or self.proc.poll() is None:
            return
        try:
            self._logf.flush()
            tail = self.log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-12:]
        except OSError:
            tail = []
        self.app.log("3D viewer failed to start (exit code %s):\n%s" % (self.proc.returncode, "\n".join(tail)))
        self.app.toggle_log(True)
        url = self._server().state.get("url", "")
        hint = ("\n\nMost common cause: the Microsoft Edge WebView2 Runtime is missing - install it from "
                "microsoft.com/edge/webview2 (Evergreen Bootstrapper).")
        if "pywebview" in " ".join(tail):
            hint = "\n\nRunning from source: install it with  pip install pywebview"
        if url.startswith("https://") and messagebox.askyesno(
                "Sketchfab Tools", "The 3D viewer window couldn't start. Details are in Activity and in\n"
                                   f"{self.log_path}{hint}\n\nOpen this model in your browser instead?"):
            import webbrowser
            webbrowser.open(url.replace("/embed?", "?"))
        elif not url.startswith("https://"):
            messagebox.showerror("Sketchfab Tools", "The 3D viewer window couldn't start. Details are in Activity "
                                                    f"and in\n{self.log_path}{hint}")

    def show(self, url, title, focus=True, uid=None):
        self._server().set_view(url, title, focus=focus, uid=uid)
        if not self.is_open():
            if self._spawn():
                self.app.log(f"Opening 3D viewer: {title}")

    def show_model(self, model, focus=True):
        name = model.get("name") or model["uid"]
        tag = " (draft)" if is_draft(model) else ""
        self.show(sketchfab_view_url(model), f"{name}{tag} - Sketchfab Tools", focus=focus, uid=model["uid"])

    def show_local(self, path, name=None, item=None):
        ext = os.path.splitext(str(path))[1].lower()
        if ext not in PREVIEW_TYPES:
            messagebox.showinfo("Sketchfab Tools", f"Preview supports {', '.join(sorted(PREVIEW_TYPES))} files.")
            return
        size = os.path.getsize(path) / 1048576
        if size > 600 and not messagebox.askyesno("Sketchfab Tools", f"This file is {size:.0f} MB. Previewing it "
                                                                     "can take a while and use a lot of memory. "
                                                                     "Continue?"):
            return
        title = f"{name or os.path.basename(path)} - preview"
        if item and item.get("mtl_override"):
            # stage the relinked MTL + its textures in a temp folder so the preview shows the new texture
            import shutil
            import tempfile
            from pathlib import Path
            from core.sketchfab_api import IMAGE_EXTS
            d = Path(tempfile.mkdtemp(prefix="skfb_preview_"))
            mtl_path = None
            for src, text in item["mtl_override"].items():
                mtl_path = d / Path(src).name
                mtl_path.write_text(text, encoding="utf-8")
            for f in item["files"]:
                if Path(f).suffix.lower() in IMAGE_EXTS and Path(f).exists():
                    shutil.copy2(f, d / Path(f).name)
            self.show(self._server().preview_url(path, name, mtl_path=mtl_path, res_dir=d), title)
            return
        self.show(self._server().preview_url(path, name), title)

    def login(self):
        self.show("https://sketchfab.com/login", "Log in to Sketchfab - Sketchfab Tools")

    def follow(self, model):
        """Called on selection change: update the window only if it's already open."""
        if self.is_open():
            self.show_model(model, focus=False)

    def close(self):
        if self.server:
            self.server.request_close()
        if self.is_open():
            try:
                self.proc.wait(timeout=1.5)
            except Exception:
                self.proc.terminate()
