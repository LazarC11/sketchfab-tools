import webbrowser
from tkinter import messagebox

from core.sketchfab_api import SketchfabClient
from ui import theme as T
from ui.pages.base import Page

APP = "Sketchfab Tools"


class AccountsPage(Page):
    key = "accounts"
    title = "Accounts"
    subtitle = "Add every Sketchfab account you manage, then switch between them in the sidebar."
    icon = "accounts"

    def build(self):
        card = T.Card(self, "Add or update an account",
                      "Find your API token on Sketchfab under Settings → Password & API. Tokens are encrypted "
                      "with your Windows login (DPAPI) and never leave this PC.")
        card.pack(fill="x")
        r = T.hrow(card.body, pady=0)
        self.name = T.field(r, "Name", 220, placeholder="e.g. Muzej Polimski")
        self.token = T.field(r, "API token", 380, show="•", placeholder="paste token")
        import customtkinter as ctk
        box = ctk.CTkFrame(r, fg_color="transparent")
        box.pack(side="left", pady=(21, 0))
        T.primary(box, "Test & save", self.save, width=120)
        T.ghost(box, "Get token ↗", lambda: webbrowser.open("https://sketchfab.com/settings/password"), width=110)

        self.table = T.Table(self, ("Name", "Username", "Plan", "Active"), (260, 240, 160, 100), height=8,
                             selectmode="browse")
        self.table.pack(fill="both", expand=True, pady=12)
        r = T.hrow(self, pady=0)
        T.secondary(r, "Use selected", self.use, width=120)
        T.danger(r, "Remove selected", self.remove, width=150)
        self.on_accounts_changed()

    def on_accounts_changed(self):
        if not hasattr(self, "table"):
            return
        self.table.clear()
        cur = self.store.current
        for a in self.store.accounts:
            self.table.insert((a["label"], "@" + a.get("username", "?"), a.get("plan", ""),
                               "● active" if a["label"] == cur else ""), iid=a["label"],
                              tags=("good",) if a["label"] == cur else ())
        self.table.show_empty("" if self.store.accounts else "No accounts yet - add one above.")

    def save(self):
        label, token = self.name.get().strip(), self.token.get().strip()
        if not label or not token:
            messagebox.showwarning(APP, "Enter a name and an API token.")
            return

        def job(ctx):
            me = SketchfabClient(token, log=ctx.log, cancelled=ctx.cancelled).me()
            plan = me.get("account") or me.get("plan") or ""
            if isinstance(plan, dict):
                plan = plan.get("name") or plan.get("slug") or ""
            return me.get("username"), str(plan)

        def done(res):
            username, plan = res
            try:
                self.store.add_or_update(label, token, username, plan)
            except Exception as e:
                messagebox.showerror(APP, f"Couldn't save the account: {e}")
                return
            self.store.current = label
            self.token.delete(0, "end")
            self.name.delete(0, "end")
            self.app.switch_account(label)
            self.app.log(f"Account '{label}' saved (@{username}{', ' + plan if plan else ''}).")
        self.app.run_task("Checking token", job, on_done=done)

    def use(self):
        sel = self.table.tree.selection()
        if sel:
            self.app.switch_account(sel[0])

    def remove(self):
        sel = self.table.tree.selection()
        if sel and messagebox.askyesno(APP, f"Remove '{sel[0]}' from this app?\n(Nothing changes on Sketchfab.)"):
            self.store.remove(sel[0])
            self.app.models = []
            self.app.refresh_accounts()
