"""Add-ons: extra sidebar pages loaded from .py files in the data folder (<data>/addons).

An add-on is one .py file with a ui.pages.base.Page subclass, written like the pages in ui/pages/. It runs with the
app's full rights, so only install files you trust. A broken add-on is reported and skipped; the app still starts."""

import importlib.util
import inspect
import re
import shutil
import sys
import traceback
from pathlib import Path

# The exe only contains modules that something imports. These are here so add-ons can use them.
import csv, datetime, hashlib, html, json, random, sqlite3, time, unicodedata, urllib.parse, uuid, webbrowser  # noqa: E401,F401

from core.accounts import config_dir


def folder():
    d = config_dir() / "addons"
    d.mkdir(parents=True, exist_ok=True)
    return d


def installed():
    """Files starting with _ are ignored."""
    return sorted(p for p in folder().glob("*.py") if not p.name.startswith("_"))


def load(path):
    """Page classes defined in one add-on file. Raises whatever the file raises."""
    from ui.pages.base import Page
    name = "sketchfab_tools_addon_" + re.sub(r"\W", "_", Path(path).stem)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    pages = [c for c in vars(mod).values() if inspect.isclass(c) and issubclass(c, Page) and c.__module__ == name]
    pages = [c for c in pages if c.key and c.title]
    if not pages:
        raise ValueError("no Page class with a key and a title in this file")
    return pages


def load_all():
    """-> ([(path, page class)], [(path, traceback text)])"""
    found, errors = [], []
    for path in installed():
        try:
            found += [(path, cls) for cls in load(path)]
        except (Exception, SystemExit):
            errors.append((path, traceback.format_exc()))
    return found, errors


def install(src):
    """Copies the file into the add-ons folder (replacing an older copy with the same name)."""
    src = Path(src)
    compile(src.read_text(encoding="utf-8-sig"), src.name, "exec")      # refuse files that can't even be parsed
    dest = folder() / src.name
    if src.resolve() != dest.resolve():
        shutil.copyfile(src, dest)
    return dest


def remove(path):
    Path(path).unlink(missing_ok=True)
