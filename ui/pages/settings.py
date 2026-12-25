import os
import subprocess
import sys
import webbrowser
from tkinter import filedialog, messagebox

import customtkinter as ctk

from core import addons, updater
from ui import theme as T
from ui.pages.base import Page
from ui.theme import C
from version import GITHUB_REPO, __version__


class SettingsPage(Page):
    key = "settings"
    title = "Settings"
    subtitle = "Updates, interface size and where your data lives."
    icon = "settings"

    def build(self):
        up = T.Card(self, "Updates",
                    "New versions come from your GitHub repository's Releases. Push a tag like v1.2.0 and "
                    "GitHub builds the .exe; the app picks it up from there.")
        up.pack(fill="x")
        r = T.hrow(up.body)
        self.repo = T.field(r, "GitHub repository (owner/repo)", 360,
                            self.store.setting("github_repo") or GITHUB_REPO, placeholder="lazar/sketchfab-tools")
        box = ctk.CTkFrame(r, fg_color="transparent")
        box.pack(side="left", pady=(21, 0))
        T.primary(box, "Check now", self.check, width=120)
        T.ghost(box, "Open releases ↗", self.open_releases, width=140)
        r = T.hrow(up.body, pady=0)
        self.auto = T.switch(r, "Check for updates when the app starts", on=self.store.setting("auto_update", True))
        self.auto.configure(command=lambda: self.store.set_setting("auto_update", bool(self.auto.get())))
        self.state = ctk.CTkLabel(r, text=f"Installed: v{__version__}", font=T.font(12), text_color=C["muted"],
                                  fg_color=C["card2"], corner_radius=6, height=26, padx=12)
        self.state.pack(side="right")
        if not updater.can_self_update():
            T.muted(up.body, "Running from source: updates open the release page instead of installing.", 11,
                    pady=(8, 0))

        ui = T.Card(self, "Interface")
        ui.pack(fill="x", pady=12)
        r = T.hrow(ui.body, pady=0)
        T.muted(r, "Size", side="left", padx=(0, 10))
        scales = ["90%", "100%", "110%", "125%", "150%"]
        cur = f"{self.store.setting('ui_scale', 100)}%"
        self.scale = T.segmented(r, scales, cur if cur in scales else "100%", command=self.set_scale)
        T.muted(r, "applies after restart", side="left", padx=(6, 0))

        ad = T.Card(self, "Add-ons")
        ad.pack(fill="x", pady=(0, 12))
        r = T.hrow(ad.body, pady=0)
        self.addon_info = T.muted(r, "", side="left")
        T.secondary(r, "Install…", self.install_addon, width=100, side="right")
        self.addon_remove = T.danger(r, "Remove…", self.remove_addon, width=100, side="right")

        data = T.Card(self, "Data")
        data.pack(fill="x")
        r = T.hrow(data.body, pady=0)
        T.muted(r, f"Accounts and settings: {self.store.path}", side="left")
        T.secondary(r, "Open folder", self.open_data, width=120, side="right")

    def check(self):
        repo = self.repo.get().strip()
        self.store.set_setting("github_repo", repo)
        self.state.configure(text="Checking …", text_color=C["muted"])

        def result(rel, error):
            if error:
                self.state.configure(text=f"Check failed: {error[:60]}", text_color=C["danger"])
            elif not rel:
                self.state.configure(text="No releases published yet", text_color=C["warn"])
            elif updater.is_newer(rel["version"], __version__):
                self.state.configure(text=f"v{rel['version']} available", text_color=C["accent"])
            else:
                self.state.configure(text=f"Up to date · v{__version__}", text_color=C["ok"])
        self.app.check_updates(silent=False, on_result=result)

    def open_releases(self):
        repo = (self.repo.get().strip() or "").strip("/")
        if repo:
            webbrowser.open(f"https://github.com/{repo}/releases")

    def set_scale(self, v):
        self.store.set_setting("ui_scale", int(v.rstrip("%")))

    def open_data(self):
        folder = str(self.store.path.parent)
        if sys.platform == "win32":
            os.startfile(folder)
        else:
            subprocess.Popen(["xdg-open", folder])

    # ---------------------------------------------------------- add-ons
    def on_show(self):
        files = addons.installed()
        errors = self.app.addon_errors
        lines = [f"{p.stem}" + (f"  ·  failed: {errors[p.name][:90]}" if p.name in errors else "") for p in files]
        self.addon_info.configure(text="\n".join(lines) or "None installed. An add-on is a .py file that adds a page.")
        self.addon_remove.configure(state="normal" if files else "disabled")

    def install_addon(self):
        path = filedialog.askopenfilename(title="Install add-on", filetypes=[("Add-on", "*.py")])
        if not path:
            return
        if not messagebox.askyesno("Sketchfab Tools", f"Install {os.path.basename(path)}?\n\nAdd-ons can do anything "
                                   "this app can, including using your accounts. Only install files you trust.",
                                   icon="warning"):
            return
        try:
            dest = addons.install(path)
        except (OSError, ValueError, SyntaxError) as e:
            messagebox.showerror("Sketchfab Tools", f"This add-on can't be installed:\n{e}")
            return
        self.on_show()
        messagebox.showinfo("Sketchfab Tools", f"{dest.stem} is installed. Restart the app to use it.")

    def remove_addon(self):
        T.popup_menu(self.addon_remove, [(p.stem, lambda p=p: self._remove(p)) for p in addons.installed()])

    def _remove(self, path):
        if messagebox.askyesno("Sketchfab Tools", f"Remove the add-on {path.stem}?"):
            addons.remove(path)
            self.on_show()
            messagebox.showinfo("Sketchfab Tools", "Removed. It disappears after a restart.")
