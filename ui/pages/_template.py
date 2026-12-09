"""Template for a new tool page. Copy this file, rename the class, add it to ui/pages/__init__.py."""

from ui import theme as T
from ui.pages.base import Page


class MyToolPage(Page):
    key = "my_tool"
    title = "My tool"
    subtitle = "One line describing what it does"
    icon = "settings"          # any key from ui.theme.ICONS

    def build(self):
        card = T.Card(self, "Options", "Explain the options here.")
        card.pack(fill="x")
        row = T.hrow(card.body)
        self.folder = T.path_field(row, "Folder", self.store.setting("my_tool_dir", ""),
                                   on_pick=lambda p: self.store.set_setting("my_tool_dir", p))
        row = T.hrow(card.body, pady=(6, 0))
        T.primary(row, "Run", self.run)

    def run(self):
        folder = self.folder.get()

        def job(ctx):                      # runs in a background thread
            ctx.log(f"Working on {folder}")
            for i in range(10):
                if ctx.cancelled():
                    break
                ctx.progress(i + 1, 10, f"step {i + 1}/10")
            return "result"

        self.app.run_task("My tool", job, on_done=lambda result: self.app.log(f"Done: {result}"))
