import customtkinter as ctk


class Page(ctk.CTkFrame):
    """Base class for a sidebar page.

    key      - unique id
    title    - sidebar + header text
    subtitle - one line under the header
    icon     - name from ui.theme.ICONS

    Optional hooks the shell calls: on_show(), on_models_changed(), on_accounts_changed().
    Useful app helpers: self.app.run_task(title, fn, *args, on_done=...), self.app.client(ctx),
    self.app.load_models(then), self.app.models, self.app.log(msg), self.store.setting()/set_setting().
    """
    key = ""
    title = ""
    subtitle = ""
    icon = ""

    def __init__(self, master, app):
        super().__init__(master, fg_color="transparent")
        self.app = app
        self.store = app.store
        self.build()

    def build(self):
        raise NotImplementedError
