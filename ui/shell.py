"""Main window: sidebar navigation, page area, status bar with a collapsible activity log,
background task runner and the update banner. Pages live in ui/pages/."""

import queue
import sys
import threading
import traceback
from pathlib import Path
from tkinter import messagebox

import customtkinter as ctk

from core import updater
from core.accounts import Store
from core.sketchfab_api import Cancelled, SketchfabClient, SketchfabError
from ui import theme as T
from ui.theme import C
from version import GITHUB_REPO, __version__

APP_TITLE = "Sketchfab Tools"
FROZEN = getattr(sys, "frozen", False)
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))


class TaskContext:
    def __init__(self, app):
        self.app = app
        self.cancel_event = threading.Event()

    def log(self, msg):
        self.app.q.put(("log", str(msg)))

    def progress(self, done, total, text=""):
        self.app.q.put(("progress", (done / total) if total else 0, text))

    def ui(self, fn, *args, **kwargs):
        """Run fn on the GUI thread."""
        import functools
        self.app.q.put(("call", functools.partial(fn, *args, **kwargs), ()))

    def cancelled(self):
        return self.cancel_event.is_set()


class App(ctk.CTk):
    def __init__(self):
        T.apply_base_theme()
        super().__init__(fg_color=C["bg"])
        self.store = Store()
        scale = self.store.setting("ui_scale", 100) / 100
        ctk.set_widget_scaling(scale)
        self.title(APP_TITLE)
        self.geometry("1320x860")
        self.minsize(1100, 700)
        if T.WIN and (BASE_DIR / "icon.ico").exists():
            try:
                self.iconbitmap(str(BASE_DIR / "icon.ico"))
            except Exception:
                pass
        T.style_tables(self)

        self.q = queue.Queue()
        from ui.viewer_manager import ViewerManager
        self.viewer = ViewerManager(self, BASE_DIR, FROZEN)
        from core.tracker import Tracker
        self.tracker = Tracker(lambda eid: self.q.put(("call", self._tracker_changed, (eid,))))
        self._announced = set()
        self.task = None
        self.mask_proc = None
        self.models = []          # shared model list of the current account
        self.pages = {}
        self.nav_buttons = {}
        self.current_page = None
        self.log_open = False
        self.unread = 0

        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()
        self._build_main()

        from ui.pages import PAGES
        for cls in PAGES:
            page = cls(self.page_area, self)
            self.pages[cls.key] = page
            if cls.key != "settings":
                self._nav_button(cls)
        self._load_addons()
        self._nav_button(next(c for c in PAGES if c.key == "settings"), bottom=True)

        self.refresh_accounts()
        self.show_page("models" if self.store.accounts else "accounts")
        self.after(80, self._drain_queue)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.log(f"{APP_TITLE} {__version__} ready.")
        self._after_update_cleanup()
        if self.store.setting("auto_update", True) and self.repo():
            self.after(1500, lambda: self.check_updates(silent=True))

    def _load_addons(self):
        from core import addons
        self.addon_errors = {}                # file name -> last line of the error, shown in Settings
        found, errors = addons.load_all()
        for path, cls in found:
            try:
                if cls.key in self.pages:
                    raise ValueError(f"page key '{cls.key}' is already used")
                page = cls(self.page_area, self)
            except Exception:
                errors.append((path, traceback.format_exc()))
                continue
            self.pages[cls.key] = page
            self._nav_button(cls)
        for path, tb in errors:
            self.addon_errors[path.name] = tb.strip().splitlines()[-1]
            self.log(f"!! Add-on {path.name} could not be loaded:\n{tb}")

    def notify_pages(self, hook):
        """Calls an optional hook on every page; one failing page (e.g. an add-on) doesn't stop the others."""
        for key, p in self.pages.items():
            if hasattr(p, hook):
                try:
                    getattr(p, hook)()
                except Exception:
                    self.log(f"!! {key}.{hook}:\n{traceback.format_exc()}")

    # ------------------------------------------------------------ layout
    def _build_sidebar(self):
        sb = ctk.CTkFrame(self, fg_color=C["sidebar"], corner_radius=0, width=232)
        sb.grid(row=0, column=0, sticky="nsw")
        sb.grid_propagate(False)
        sb.pack_propagate(False)
        head = ctk.CTkFrame(sb, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(22, 18))
        logo = ctk.CTkLabel(head, text="◆", font=T.font(22, "bold"), text_color=C["accent"], width=30)
        logo.pack(side="left")
        tb = ctk.CTkFrame(head, fg_color="transparent")
        tb.pack(side="left", padx=(8, 0))
        ctk.CTkLabel(tb, text=APP_TITLE, font=T.font(16, "bold"), text_color=C["text"], height=20).pack(anchor="w")
        ctk.CTkLabel(tb, text=f"v{__version__}", font=T.font(11), text_color=C["faint"], height=14).pack(anchor="w")

        ctk.CTkLabel(sb, text="TOOLS", font=T.font(10, "bold"), text_color=C["faint"]).pack(anchor="w", padx=22,
                                                                                          pady=(6, 4))
        self.nav = ctk.CTkFrame(sb, fg_color="transparent")
        self.nav.pack(fill="x", padx=10)

        # bottom: account switcher + settings
        self.nav_bottom = ctk.CTkFrame(sb, fg_color="transparent")
        self.nav_bottom.pack(side="bottom", fill="x", padx=10, pady=(0, 14))
        acc = ctk.CTkFrame(sb, fg_color=C["card"], corner_radius=6, border_width=0, border_color=C["border"])
        acc.pack(side="bottom", fill="x", padx=12, pady=(0, 10))
        ctk.CTkLabel(acc, text="ACCOUNT", font=T.font(10, "bold"), text_color=C["faint"]).pack(anchor="w", padx=12,
                                                                                             pady=(10, 2))
        self.account_var = ctk.StringVar(value="")
        self.account_menu = ctk.CTkOptionMenu(acc, variable=self.account_var, values=["(none)"], height=32,
                                              corner_radius=6, fg_color=C["card2"], button_color=C["card2"],
                                              button_hover_color=C["border"], font=T.font(13),
                                              dropdown_font=T.font(13), command=self.switch_account)
        self.account_menu.pack(fill="x", padx=10)
        self.account_info = ctk.CTkLabel(acc, text="", font=T.font(11), text_color=C["muted"], anchor="w")
        self.account_info.pack(fill="x", padx=12, pady=(4, 10))

    def _nav_button(self, cls, bottom=False):
        parent = self.nav_bottom if bottom else self.nav
        glyph = T.icon(cls.icon)
        row = ctk.CTkFrame(parent, fg_color="transparent", corner_radius=6, height=40)
        row.pack(fill="x", pady=2)
        b = ctk.CTkButton(row, text=f"   {cls.title}", anchor="w", height=40, corner_radius=6,
                          fg_color="transparent", hover_color=C["card"], text_color=C["muted"],
                          font=T.font(14), command=lambda k=cls.key: self.show_page(k))
        b.pack(fill="x")
        bar = ctk.CTkFrame(row, width=3, height=20, corner_radius=2, fg_color=C["accent"])
        b._bar = bar
        if glyph:
            ic = ctk.CTkLabel(row, text=glyph, font=(T.ICON_FONT, 14), text_color=C["muted"], width=20,
                              fg_color="transparent")
            ic.place(x=14, rely=0.5, anchor="w")
            ic.bind("<Button-1>", lambda e, k=cls.key: self.show_page(k))
            b.configure(text=f"        {cls.title}")
            b._icon_label = ic

            def hover(on, k=cls.key):
                if self.current_page != k:
                    ic.configure(fg_color=C["card"] if on else C["sidebar"])
            b.bind("<Enter>", lambda e: hover(True), add="+")
            b.bind("<Leave>", lambda e: hover(False), add="+")
            def ic_hover(on, k=cls.key):
                if self.current_page != k:
                    b.configure(fg_color=C["card"] if on else "transparent")
                    ic.configure(fg_color=C["card"] if on else C["sidebar"])
            ic.bind("<Enter>", lambda e: ic_hover(True))
            ic.bind("<Leave>", lambda e: ic_hover(False))
        b._base_title = cls.title
        b._pad = "        " if glyph else "   "
        self.nav_buttons[cls.key] = b

    def _build_main(self):
        main = ctk.CTkFrame(self, fg_color=C["bg"], corner_radius=0)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(2, weight=1)

        # update banner (hidden until needed)
        self.banner = ctk.CTkFrame(main, fg_color=C["accent_soft"], corner_radius=6, border_width=0,
                                   border_color=C["accent"])
        self.banner_text = ctk.CTkLabel(self.banner, text="", font=T.font(13), text_color=C["text"])
        self.banner_text.pack(side="left", padx=14, pady=8)
        T.ghost(self.banner, "Later", lambda: self.banner.grid_forget(), width=70, side="right")
        self.banner_btn = T.primary(self.banner, "Update now", lambda: None, width=110, side="right")

        header = ctk.CTkFrame(main, fg_color="transparent")
        header.grid(row=1, column=0, sticky="ew", padx=32, pady=(18, 10))
        self.page_title = ctk.CTkLabel(header, text="", font=T.font(20, "bold"), text_color=C["text"], height=26)
        self.page_title.pack(anchor="w")
        self.page_sub = ctk.CTkLabel(header, text="", font=T.font(13), text_color=C["muted"], height=18)
        self.page_sub.pack(anchor="w", pady=(2, 0))

        self.page_area = ctk.CTkFrame(main, fg_color="transparent")
        self.page_area.grid(row=2, column=0, sticky="nsew", padx=32)
        self.page_area.grid_columnconfigure(0, weight=1)
        self.page_area.grid_rowconfigure(0, weight=1)

        # activity log (collapsible) + status bar
        self.logwrap = ctk.CTkFrame(main, fg_color=C["card"], corner_radius=6, border_width=0,
                                    border_color=C["border"])
        self.logbox = ctk.CTkTextbox(self.logwrap, height=170, font=(T.MONO, 12), fg_color=C["card"],
                                     text_color=C["muted"], wrap="word")
        self.logbox.pack(fill="both", expand=True, padx=6, pady=6)
        self.logbox.configure(state="disabled")

        bar = ctk.CTkFrame(main, fg_color="transparent", height=44)
        bar.grid(row=4, column=0, sticky="ew", padx=32, pady=(8, 14))
        self.status_dot = ctk.CTkLabel(bar, text="●", font=T.font(12), text_color=C["faint"], width=14)
        self.status_dot.pack(side="left")
        self.status = ctk.CTkLabel(bar, text="Ready", font=T.font(12), text_color=C["muted"], anchor="w", width=380)
        self.status.pack(side="left", padx=(6, 12))
        self.progress = ctk.CTkProgressBar(bar, height=6, corner_radius=3, progress_color=C["accent"],
                                           fg_color=C["card2"])
        self.progress.set(0)
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 14))
        self.log_btn = T.ghost(bar, "Activity ▴", self.toggle_log, width=110, side="right")
        self.cancel_btn = T.ghost(bar, "Cancel", self.cancel_task, width=80, side="right")
        self.cancel_btn.configure(state="disabled")

    # ------------------------------------------------------------ navigation
    def show_page(self, key):
        if self.current_page:
            # not grid_remove(): customtkinter would show the page again when the display scaling changes
            self.pages[self.current_page].grid_forget()
        page = self.pages[key]
        page.grid(row=0, column=0, sticky="nsew")
        self.current_page = key
        self.page_title.configure(text=page.title)
        self.page_sub.configure(text=page.subtitle)
        for k, b in self.nav_buttons.items():
            on = k == key
            b.configure(fg_color="transparent", text_color=C["text"] if on else C["muted"],
                        font=T.font(14, "bold" if on else "normal"))
            if on:
                b._bar.place(x=0, rely=0.5, anchor="w")
            else:
                b._bar.place_forget()
            if hasattr(b, "_icon_label"):
                b._icon_label.configure(text_color=C["accent"] if on else C["muted"], fg_color=C["sidebar"])
        if hasattr(page, "on_show"):
            page.on_show()

    def toggle_log(self, force=None):
        self.log_open = (not self.log_open) if force is None else force
        if self.log_open:
            self.logwrap.grid(row=3, column=0, sticky="ew", padx=32, pady=(10, 0))
            self.unread = 0
        else:
            self.logwrap.grid_forget()
        self._update_log_btn()

    def _update_log_btn(self):
        arrow = "▾" if self.log_open else "▴"
        badge = f"  ({self.unread})" if self.unread and not self.log_open else ""
        self.log_btn.configure(text=f"Activity{badge} {arrow}")

    def log(self, msg):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", msg + "\n")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")
        if not self.log_open:
            self.unread += 1
            self._update_log_btn()

    def set_status(self, text, kind="idle"):
        color = {"idle": C["faint"], "busy": C["accent"], "ok": C["ok"], "error": C["danger"]}[kind]
        self.status_dot.configure(text_color=color)
        self.status.configure(text=text[:70])

    # ------------------------------------------------------------ accounts
    def refresh_accounts(self):
        labels = self.store.labels()
        self.account_menu.configure(values=labels or ["(none)"])
        cur = self.store.current if self.store.current in labels else (labels[0] if labels else "(none)")
        self.account_var.set(cur)
        a = self.store.get(cur)
        self.account_info.configure(
            text=(f"@{a.get('username', '?')}" + (f" · {a['plan']}" if a.get("plan") else "")) if a
            else "No account yet")
        self.notify_pages("on_accounts_changed")

    def switch_account(self, label):
        if label in self.store.labels():
            self.store.current = label
            self.models = []
            self.refresh_accounts()
            self.notify_pages("on_models_changed")
            self.log(f"Switched to account: {label}")

    def current_plan(self):
        a = self.store.get(self.account_var.get())
        return (a or {}).get("plan", "")

    def client(self, ctx):
        label = self.account_var.get()
        token = self.store.token(label) if label in self.store.labels() else None
        if not token:
            raise SketchfabError("No account selected. Add one under Accounts.")
        return SketchfabClient(token, log=ctx.log, cancelled=ctx.cancelled)

    def load_models(self, then=None):
        def job(ctx):
            return self.client(ctx).list_models(
                progress=lambda page, n: ctx.progress(0, 1, f"Loading models · page {page} · {n} found"))

        def done(models):
            from core.sketchfab_api import is_draft
            self.models = models
            self.log(f"Loaded {len(models)} models ({sum(1 for m in models if is_draft(m))} drafts).")
            self.notify_pages("on_models_changed")
            if then:
                then()
        self.run_task("Loading models", job, on_done=done)

    # ------------------------------------------------------------ tasks
    def busy(self):
        return self.task is not None or self.mask_proc is not None

    def run_task(self, title, fn, *args, on_done=None):
        if self.busy():
            messagebox.showinfo(APP_TITLE, "Another task is still running. Wait for it or press Cancel.")
            return
        ctx = TaskContext(self)
        self.task = ctx
        self.cancel_btn.configure(state="normal", text_color=C["danger"])
        self.set_status(title + " …", "busy")
        self.progress.set(0)
        self.log(f"── {title}")

        def worker():
            result, error = None, None
            try:
                result = fn(ctx, *args)
            except Cancelled:
                error = "Cancelled"
            except SketchfabError as e:
                error = f"{e} {e.body or ''}".strip()
            except Exception as e:
                error = f"{type(e).__name__}: {e}"
                ctx.log(traceback.format_exc())
            self.q.put(("done", title, result, error, on_done))
        threading.Thread(target=worker, daemon=True).start()

    def cancel_task(self):
        if self.task:
            self.task.cancel_event.set()
            self.set_status("Cancelling …", "busy")
        if self.mask_proc:
            try:
                self.mask_proc.terminate()
            except Exception:
                pass

    def task_finished(self, text, ok=True):
        self.cancel_btn.configure(state="disabled", text_color=C["muted"])
        self.set_status(text, "ok" if ok else "error")
        if ok:
            self.progress.set(1)

    def _drain_queue(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "log":
                    self.log(item[1])
                elif kind == "progress":
                    self.progress.set(max(0, min(1, item[1])))
                    if item[2]:
                        self.set_status(item[2], "busy")
                elif kind == "call":
                    item[1](*item[2])
                elif kind == "done":
                    _, title, result, error, on_done = item
                    self.task = None
                    if error:
                        self.log(f"!! {title}: {error}")
                        self.task_finished(f"{title} failed: {error}", ok=False)
                        if error != "Cancelled":
                            self.toggle_log(True)
                    else:
                        self.task_finished(f"{title} · done")
                        if on_done:
                            on_done(result)
                elif kind == "mask_done":
                    self.mask_proc = None
                    self.task_finished(item[1], ok=item[2])
        except queue.Empty:
            pass
        except Exception:
            self.log(traceback.format_exc())
        self.after(80, self._drain_queue)

    def _on_close(self):
        try:
            self.viewer.close()
        except Exception:
            pass
        if self.mask_proc:
            try:
                self.mask_proc.terminate()
            except Exception:
                pass
        self.destroy()

    # ------------------------------------------------------------ transfers
    def set_nav_badge(self, key, n):
        b = self.nav_buttons.get(key)
        if b:
            b.configure(text=f"{b._pad}{b._base_title}" + (f"  ({n})" if n else ""))

    def _tracker_changed(self, eid):
        self.set_nav_badge("transfers", self.tracker.active_count())
        page = self.pages.get("transfers")
        if page:
            page.refresh()
        e = self.tracker.get(eid) if eid else None
        if not e:
            return
        if e["phase"] in ("done", "failed") and eid not in self._announced:
            self._announced.add(eid)
            from core.tracker import describe
            self.log(f"{e['name']}: {describe(e)}")
            if e["phase"] == "done" and e.get("detail"):
                d = e["detail"]
                keep = {k: d[k] for k in ("thumbnails", "faceCount", "vertexCount", "publishedAt", "name",
                                          "viewerUrl") if k in d}
                for m in self.models:
                    if m["uid"] == e["uid"]:
                        m.update(keep)
                        break
                else:
                    if e["kind"] == "upload":
                        self.models.insert(0, d)
            self.notify_pages("on_models_changed")
            if self.tracker.active_count() == 0:
                failed = sum(1 for x in self.tracker.all() if x["phase"] == "failed" and x["id"] in self._announced)
                self.set_status("All transfers finished" + (f" · {failed} failed" if failed else ""),
                                "error" if failed else "ok")
        elif e["phase"] in ("uploading", "processing"):
            p = self.pages.get("models")
            if p and e.get("uid"):
                p.transfer_progress(e["uid"])

    # ------------------------------------------------------------ updates
    def _after_update_cleanup(self):
        import os
        import shutil
        from core.accounts import config_dir
        marker = config_dir() / "updated.json"
        if marker.exists():
            try:
                marker.unlink()
            except OSError:
                pass
            self.set_status(f"Updated to v{__version__}", "ok")
            self.log(f"Updated to v{__version__}. The previous version is kept as {sys.executable}.bak")
        try:  # leftover downloads from earlier updates
            shutil.rmtree(updater.download_dir(), ignore_errors=True)
        except Exception:
            pass

    def repo(self):
        return (self.store.setting("github_repo") or GITHUB_REPO or "").strip()

    def check_updates(self, silent=False, on_result=None):
        repo = self.repo()
        if not repo:
            if not silent:
                messagebox.showinfo(APP_TITLE, "Set your GitHub repository under Settings → Updates first.")
            return

        def worker():
            try:
                rel = updater.latest_release(repo)
                self.q.put(("call", self._update_result, (rel, None, silent, on_result)))
            except Exception as e:
                self.q.put(("call", self._update_result, (None, str(e), silent, on_result)))
        threading.Thread(target=worker, daemon=True).start()

    def _update_result(self, rel, error, silent, on_result):
        if on_result:
            on_result(rel, error)
        if error:
            if not silent:
                self.log(f"Update check failed: {error}")
            return
        if rel and updater.is_newer(rel["version"], __version__):
            self.banner_text.configure(text=f"Version {rel['version']} is available (you have {__version__}).")
            self.banner_btn.configure(command=lambda: self.install_update(rel))
            self.banner.grid(row=0, column=0, sticky="ew", padx=32, pady=(16, 0))
        elif not silent:
            self.log(f"You're on the latest version ({__version__}).")

    def install_update(self, rel):
        notes = (rel.get("notes") or "").strip()
        if len(notes) > 900:
            notes = notes[:900] + " …"
        if not updater.can_self_update():
            if messagebox.askyesno(APP_TITLE, f"Version {rel['version']} is out.\n\n{notes}\n\n"
                                              "Self-update only works in the built .exe. Open the release page?"):
                import webbrowser
                webbrowser.open(rel["page"])
            return
        if not rel.get("asset_url"):
            messagebox.showerror(APP_TITLE, "That release has no .exe attached yet (is the build still running?).")
            return
        if not messagebox.askyesno(APP_TITLE, f"Install version {rel['version']}?\n\n{notes}\n\n"
                                              "The app restarts when it's done."):
            return
        import os
        dest = os.path.join(updater.download_dir(), rel["asset_name"])

        def job(ctx):
            updater.download(rel["asset_url"], dest,
                             progress=lambda d, t: ctx.progress(d, t or 1, f"Downloading update · {d // 1048576} MB"),
                             cancelled=ctx.cancelled)
            return dest

        def done(path):
            updater.replace_and_restart(path)
            self.log("Restarting into the new version …")
            self.after(300, self._on_close)
        self.run_task(f"Updating to {rel['version']}", job, on_done=done)
