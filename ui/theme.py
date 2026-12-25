"""Look & feel: colors, fonts, icons and small widget helpers shared by all pages."""

import sys
import tkinter as tk
from tkinter import filedialog, ttk

import customtkinter as ctk

WIN = sys.platform == "win32"
FONT = "Segoe UI" if WIN else "DejaVu Sans"
MONO = "Cascadia Mono" if WIN else "DejaVu Sans Mono"
ICON_FONT = "Segoe MDL2 Assets"  # ships with Windows 10 and 11

C = {
    "bg": "#141519",
    "sidebar": "#0e0f12",
    "card": "#1c1d23",
    "card2": "#25272e",
    "border": "#2d2f37",
    "text": "#e9eaee",
    "muted": "#8d919c",
    "faint": "#5d616b",
    "accent": "#4f8cff",
    "accent_hover": "#3b74e0",
    "accent_soft": "#1f2f4d",
    "danger": "#e5484d",
    "danger_hover": "#c63a3f",
    "warn": "#f5a524",
    "ok": "#3fb67a",
    "row_alt": "#191a1f",
}

# Segoe MDL2 Assets glyphs (Windows only; other systems show no icon)
ICONS = {
    "accounts": "", "models": "", "upload": "", "drafts": "",
    "photos": "", "masks": "", "settings": "", "refresh": "",
    "folder": "", "more": "", "update": "", "search": "",
    "globe": "\ue774", "addon": "\uea86",
}


def icon(name):
    return ICONS.get(name, "") if WIN else ""


def font(size=13, weight="normal"):
    return ctk.CTkFont(family=FONT, size=size, weight=weight)


def apply_base_theme():
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")


def style_tables(root, scale=1.0):
    """ttk knows nothing about customtkinter's scaling, so sizes are given in real pixels (negative font sizes).
    Called again by the tables whenever the scaling changes."""
    def px(n):
        return max(1, round(n * scale))
    st = ttk.Style(root)
    st.theme_use("clam")
    st.configure("Modern.Treeview", background=C["card"], fieldbackground=C["card"], foreground=C["text"],
                 rowheight=px(32), borderwidth=0, relief="flat", font=(FONT, -px(13)))
    st.configure("Modern.Treeview.Heading", background=C["card"], foreground=C["muted"], relief="flat",
                 borderwidth=0, padding=(px(8), px(8)), font=(FONT, -px(12), "bold"))
    st.map("Modern.Treeview", background=[("selected", C["accent_soft"])], foreground=[("selected", "#ffffff")])
    st.map("Modern.Treeview.Heading", background=[("active", C["card2"])])
    st.layout("Modern.Treeview", [("Modern.Treeview.treearea", {"sticky": "nswe"})])
    st.layout("Modern.Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
        "sticky": "ns", "children": [("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
    st.configure("Modern.Vertical.TScrollbar", background=C["border"], troughcolor=C["card"], bordercolor=C["card"],
                 lightcolor=C["border"], darkcolor=C["border"], relief="flat", borderwidth=0, width=px(8),
                 arrowsize=0, gripcount=0)
    st.map("Modern.Vertical.TScrollbar", background=[("active", C["faint"]), ("pressed", C["faint"])])


# ---------------------------------------------------------------- widgets
class Card(ctk.CTkFrame):
    """Rounded panel with optional title/subtitle; put content in .body"""

    def __init__(self, master, title=None, subtitle=None, **kw):
        super().__init__(master, fg_color=C["card"], corner_radius=6, border_width=0,
                         border_color=C["border"], **kw)
        if title:
            ctk.CTkLabel(self, text=title.upper(), font=font(11, "bold"), text_color=C["muted"]
                         ).pack(anchor="w", padx=18, pady=(14, 0))
        if subtitle:
            ctk.CTkLabel(self, text=subtitle, font=font(12), text_color=C["muted"], justify="left",
                         wraplength=900).pack(anchor="w", padx=18, pady=(2, 0))
        self.body = ctk.CTkFrame(self, fg_color="transparent")
        self.body.pack(fill="both", expand=True, padx=18, pady=(10 if title or subtitle else 14, 16))


def hrow(parent, pady=(0, 10), expand=False):
    f = ctk.CTkFrame(parent, fg_color="transparent")
    f.pack(fill="both" if expand else "x", expand=expand, pady=pady)
    return f


def field(parent, label, width=200, value="", placeholder="", show=None, side="left", padx=(0, 14)):
    """Small muted label above an input. Returns the entry."""
    box = ctk.CTkFrame(parent, fg_color="transparent")
    box.pack(side=side, padx=padx, anchor="n")
    ctk.CTkLabel(box, text=label, font=font(11), text_color=C["muted"], height=18).pack(anchor="w", pady=(0, 3))
    e = ctk.CTkEntry(box, width=width, height=34, corner_radius=6, border_width=0, border_color=C["border"],
                     fg_color=C["card2"], placeholder_text=placeholder or None, show=show, font=font(13))
    if value not in ("", None):
        e.insert(0, str(value))
    e.pack(anchor="w")
    return e


def option(parent, label, values, value=None, width=200, command=None):
    box = ctk.CTkFrame(parent, fg_color="transparent")
    box.pack(side="left", padx=(0, 14), anchor="n")
    ctk.CTkLabel(box, text=label, font=font(11), text_color=C["muted"], height=18).pack(anchor="w", pady=(0, 3))
    m = ctk.CTkOptionMenu(box, values=values, width=width, height=34, corner_radius=6, fg_color=C["card2"],
                          button_color=C["card2"], button_hover_color=C["border"], font=font(13),
                          dropdown_font=font(13), command=command)
    m.set(value if value is not None else values[0])
    m.pack(anchor="w")
    return m


def switch(parent, text, on=False, side="left"):
    s = ctk.CTkSwitch(parent, text=text, font=font(13), progress_color=C["accent"], button_color="#ffffff",
                      button_hover_color="#dddddd")
    if on:
        s.select()
    s.pack(side=side, padx=(0, 22), pady=4)
    return s


def segmented(parent, values, value=None, command=None, side="left"):
    s = ctk.CTkSegmentedButton(parent, values=values, command=command, height=32, corner_radius=6,
                               font=font(12), fg_color=C["card2"], unselected_color=C["card2"],
                               unselected_hover_color=C["border"], selected_color=C["accent"],
                               selected_hover_color=C["accent_hover"])
    s.set(value or values[0])
    s.pack(side=side, padx=(0, 12))
    return s


def _btn(parent, text, cmd, width, fg, hover, text_color="#ffffff", border=0, side="left", bold=False):
    b = ctk.CTkButton(parent, text=text, command=cmd, width=width, height=34, corner_radius=6, fg_color=fg,
                      hover_color=hover, text_color=text_color, border_width=border, border_color=C["border"],
                      font=font(13, "bold" if bold else "normal"))
    b.pack(side=side, padx=(0, 8) if side == "left" else (8, 0))
    return b


def icon_button(parent, ic, cmd, fallback="", side="left", width=34):
    """Square icon button (Segoe MDL2 glyph on Windows, short text elsewhere)."""
    glyph = icon(ic)
    b = ctk.CTkButton(parent, text=glyph or fallback, command=cmd, width=width if glyph else max(width, 80),
                      height=34, corner_radius=6, fg_color=C["card2"], hover_color=C["border"],
                      border_width=0, border_color=C["border"], text_color=C["text"],
                      font=(ICON_FONT, 13) if glyph else font(13))
    b.pack(side=side, padx=(0, 8) if side == "left" else (8, 0))
    return b


def primary(parent, text, cmd, width=130, side="left"):
    return _btn(parent, text, cmd, width, C["accent"], C["accent_hover"], side=side, bold=True)


def secondary(parent, text, cmd, width=120, side="left"):
    return _btn(parent, text, cmd, width, C["card2"], C["border"], C["text"], side=side)


def ghost(parent, text, cmd, width=100, side="left"):
    return _btn(parent, text, cmd, width, "transparent", C["card2"], C["muted"], side=side)


def danger(parent, text, cmd, width=120, side="left"):
    return _btn(parent, text, cmd, width, "transparent", "#3a1d20", C["danger"], side=side)


def muted(parent, text, size=12, side=None, **pack):
    lb = ctk.CTkLabel(parent, text=text, font=font(size), text_color=C["muted"], justify="left", anchor="w")
    if side:
        lb.pack(side=side, **pack)
    else:
        lb.pack(anchor="w", **pack)
    return lb


def path_field(parent, label, value="", width=520, on_pick=None, file=False, filetypes=None):
    """Entry + folder button. Returns the entry."""
    box = ctk.CTkFrame(parent, fg_color="transparent")
    box.pack(side="left", padx=(0, 14), anchor="n")
    ctk.CTkLabel(box, text=label, font=font(11), text_color=C["muted"], height=18).pack(anchor="w", pady=(0, 3))
    row = ctk.CTkFrame(box, fg_color="transparent")
    row.pack(anchor="w")
    e = ctk.CTkEntry(row, width=width, height=34, corner_radius=6, border_width=0, border_color=C["border"],
                     fg_color=C["card2"], font=font(13))
    if value:
        e.insert(0, value)
    e.pack(side="left")

    def pick():
        if file:
            p = filedialog.askopenfilename(filetypes=filetypes or [("All", "*")])
        else:
            p = filedialog.askdirectory(initialdir=e.get() or None)
        if p:
            import os
            e.delete(0, "end")
            e.insert(0, os.path.normpath(p))
            if on_pick:
                on_pick(e.get())
    b = ctk.CTkButton(row, text=icon("folder") or "…", width=38, height=34, corner_radius=6, fg_color=C["card2"],
                      hover_color=C["border"], border_width=0, border_color=C["border"], text_color=C["text"],
                      font=(ICON_FONT, 13) if WIN else font(13), command=pick)
    b.pack(side="left", padx=(6, 0))
    return e


class Table(ctk.CTkFrame):
    """ttk.Treeview in a rounded card with zebra rows, sortable headers and a slim scrollbar."""

    def __init__(self, master, columns, widths, height=12, selectmode="extended", stretch_col=0):
        """height: rows to ask for at most; tables grow with the page and mustn't push out what's below them."""
        super().__init__(master, fg_color=C["card"], corner_radius=6, border_width=0, border_color=C["border"])
        inner = ctk.CTkFrame(self, fg_color=C["card"])
        inner.pack(fill="both", expand=True, padx=8, pady=8)
        self.tree = ttk.Treeview(inner, columns=columns, show="headings", height=min(height, 2), selectmode=selectmode,
                                 style="Modern.Treeview")
        for i, (c, w) in enumerate(zip(columns, widths)):
            self.tree.heading(c, text=c.upper(), anchor="w", command=lambda c=c: self.sort(c, False))
            self.tree.column(c, anchor="w", stretch=(i == stretch_col))
        self._widths = dict(zip(columns, widths))
        self._table_scale = None
        self._scale_table()
        sb = ttk.Scrollbar(inner, orient="vertical", command=self.tree.yview, style="Modern.Vertical.TScrollbar")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        t = self.tree
        t.tag_configure("odd", background=C["row_alt"])
        t.tag_configure("draft", foreground=C["warn"])
        t.tag_configure("bad", foreground=C["danger"])
        t.tag_configure("dim", foreground=C["faint"])
        t.tag_configure("good", foreground=C["ok"])
        self.empty = ctk.CTkLabel(inner, text="", font=font(13), text_color=C["faint"], fg_color=C["card"])

    def _scale_table(self):
        s = self._get_widget_scaling()
        if s == self._table_scale:
            return
        for c, w in self._widths.items():
            if self._table_scale:                   # keep columns the user has dragged
                w = self.tree.column(c, "width") / self._table_scale
            self.tree.column(c, width=round(w * s), minwidth=round(50 * s))
        self._table_scale = s
        style_tables(self.winfo_toplevel(), s)

    def _set_scaling(self, *args, **kw):
        super()._set_scaling(*args, **kw)
        if hasattr(self, "_table_scale"):
            self._scale_table()

    def clear(self):
        self.tree.delete(*self.tree.get_children())

    def insert(self, values, iid=None, tags=()):
        n = len(self.tree.get_children())
        tags = tuple(tags) + (("odd",) if n % 2 else ())
        self.tree.insert("", "end", iid=iid, values=values, tags=tags)

    def show_empty(self, text):
        if text and not self.tree.get_children():
            self.empty.configure(text=text)
            self.empty.place(relx=0.5, rely=0.5, anchor="center")
        else:
            self.empty.place_forget()

    def restripe(self):
        for i, k in enumerate(self.tree.get_children()):
            tags = [t for t in self.tree.item(k, "tags") if t != "odd"]
            if i % 2:
                tags.append("odd")
            self.tree.item(k, tags=tags)

    def sort(self, col, reverse):
        from core.photo_tools import natural_key
        rows = [(self.tree.set(k, col), k) for k in self.tree.get_children("")]

        def key(v):
            s = v[0].replace(",", "").replace(" days", "")
            try:
                return (0, float(s))
            except ValueError:
                return (1, natural_key(v[0]))
        rows.sort(key=key, reverse=reverse)
        for i, (_, k) in enumerate(rows):
            self.tree.move(k, "", i)
        self.restripe()
        for c in self.tree["columns"]:
            self.tree.heading(c, text=c.upper())
        self.tree.heading(col, text=col.upper() + ("  ▼" if reverse else "  ▲"),
                          command=lambda: self.sort(col, not reverse))


def popup_menu(widget, items):
    """Dark popup menu under a widget. items: [(label, callback) | None for separator]"""
    scale = ctk.ScalingTracker.get_widget_scaling(widget)
    m = tk.Menu(widget, tearoff=0, bg=C["card2"], fg=C["text"], activebackground=C["accent"],
                activeforeground="#ffffff", bd=0, relief="flat", font=(FONT, -round(13 * scale)))
    for it in items:
        if it is None:
            m.add_separator()
        else:
            m.add_command(label="  " + it[0] + "      ", command=it[1])
    x, y = widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height() + 4
    try:
        m.tk_popup(x, y)
    finally:
        m.grab_release()
