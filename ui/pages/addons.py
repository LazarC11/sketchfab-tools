import os
import subprocess
import sys
from tkinter import filedialog, messagebox

from core import addons
from ui import theme as T
from ui.pages.base import Page

APP = "Sketchfab Tools"


class AddonsPage(Page):
    key = "addons"
    title = "Add-ons"
    subtitle = "Extra pages for this PC only. An add-on is a .py file; it stays installed when the app updates."
    icon = "addon"

    def build(self):
        self.loaded = {}                 # file name -> page titles running now
        self.errors = {}                 # file name -> last line of the error
        self.stale = set()               # replaced or removed since the app started
        bar = T.hrow(self, pady=(0, 12))
        T.primary(bar, "Install add-on…", self.install, width=140)
        T.secondary(bar, "Open folder", self.open_folder, width=110)
        T.danger(bar, "Remove selected", self.remove, width=140, side="right")
        self.table = T.Table(self, ("File", "Page", "Status"), (260, 240, 460), stretch_col=2)
        self.table.pack(fill="both", expand=True)

    def on_show(self):
        self.table.clear()
        files = {p.name for p in addons.installed()}
        for name in sorted(files | (self.stale & set(self.loaded))):
            if name not in files:
                status, tag = "Removed - gone after a restart", "dim"
            elif name in self.stale:
                status, tag = "Restart the app to use the new version", "draft"
            elif name in self.errors:
                status, tag = f"Failed: {self.errors[name]}", "bad"
            elif name in self.loaded:
                status, tag = "Running", "good"
            else:
                status, tag = "Starts after a restart", "draft"
            self.table.insert((name, ", ".join(self.loaded.get(name, [])), status), iid=name, tags=(tag,))
        self.table.show_empty("No add-ons installed. Click Install add-on… and pick the .py file.")

    def install(self):
        path = filedialog.askopenfilename(title="Install add-on", filetypes=[("Add-on", "*.py")])
        if not path:
            return
        name = os.path.basename(path)
        if name.startswith("_"):
            messagebox.showerror(APP, "Add-on file names can't start with an underscore.")
            return
        if not messagebox.askyesno(APP, f"Install {name}?\n\nAdd-ons can do anything this app can, including using "
                                        "your accounts. Only install files you trust.", icon="warning"):
            return
        try:
            dest = addons.install(path)
        except (OSError, ValueError, SyntaxError) as e:
            messagebox.showerror(APP, f"This add-on can't be installed:\n{e}")
            return
        if name in self.loaded:
            self.stale.add(name)
            messagebox.showinfo(APP, f"{name} is updated. Restart the app to use the new version.")
        else:
            self.errors.pop(name, None)
            self.app.load_addon(dest)            # new ones start right away
            if name in self.errors:
                messagebox.showerror(APP, f"{name} is installed but doesn't start:\n{self.errors[name]}")
        self.on_show()

    def remove(self):
        sel = [p for p in addons.installed() if p.name in self.table.tree.selection()]
        if not sel:
            messagebox.showinfo(APP, "Select an add-on first.")
            return
        if messagebox.askyesno(APP, "Remove " + ", ".join(p.name for p in sel) + "?"):
            for p in sel:
                addons.remove(p)
                self.errors.pop(p.name, None)
                if p.name in self.loaded:
                    self.stale.add(p.name)
            self.on_show()

    def open_folder(self):
        folder = str(addons.folder())
        if sys.platform == "win32":
            os.startfile(folder)
        else:
            subprocess.Popen(["xdg-open", folder])
