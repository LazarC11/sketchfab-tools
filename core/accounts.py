"""Multiple Sketchfab accounts + app settings.

Tokens are encrypted with Windows DPAPI (tied to your Windows user), so the
accounts file is useless if copied to another PC or user. On non-Windows
systems (development only) tokens are just base64-encoded.
"""

import base64
import json
import os
import sys
from pathlib import Path

APP_NAME = "SketchfabTools"


def config_dir():
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / APP_NAME
    d.mkdir(parents=True, exist_ok=True)
    return d


# ---------- DPAPI ----------
if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32

    def _blob(data: bytes):
        buf = ctypes.create_string_buffer(data, len(data))
        return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _protect(data: bytes) -> bytes:
        blob_in, _keep = _blob(data)
        blob_out = _BLOB()
        if not _crypt32.CryptProtectData(ctypes.byref(blob_in), "SketchfabTools", None, None, None, 0,
                                         ctypes.byref(blob_out)):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)

    def _unprotect(data: bytes) -> bytes:
        blob_in, _keep = _blob(data)
        blob_out = _BLOB()
        if not _crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0,
                                           ctypes.byref(blob_out)):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            _kernel32.LocalFree(blob_out.pbData)

    ENCRYPTION = "dpapi"
else:
    def _protect(data: bytes) -> bytes:
        return data

    def _unprotect(data: bytes) -> bytes:
        return data

    ENCRYPTION = "none"


def encrypt_token(token: str) -> str:
    return base64.b64encode(_protect(token.encode())).decode()


def decrypt_token(enc: str) -> str:
    return _unprotect(base64.b64decode(enc)).decode()


# ---------- store ----------
class Store:
    def __init__(self, path=None):
        self.path = Path(path) if path else config_dir() / "accounts.json"
        self.data = {"accounts": [], "current": None, "settings": {}}
        self.load()

    def load(self):
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    # accounts
    @property
    def accounts(self):
        return self.data["accounts"]

    def labels(self):
        return [a["label"] for a in self.accounts]

    def get(self, label):
        return next((a for a in self.accounts if a["label"] == label), None)

    def token(self, label):
        a = self.get(label)
        return decrypt_token(a["token"]) if a else None

    def add_or_update(self, label, token, username=None, plan=None):
        a = self.get(label)
        if a is None:
            a = {"label": label}
            self.accounts.append(a)
        a["token"] = encrypt_token(token)
        a["encryption"] = ENCRYPTION
        if username is not None:
            a["username"] = username
        if plan is not None:
            a["plan"] = plan
        if not self.data.get("current"):
            self.data["current"] = label
        self.save()

    def remove(self, label):
        self.data["accounts"] = [a for a in self.accounts if a["label"] != label]
        if self.data.get("current") == label:
            self.data["current"] = self.accounts[0]["label"] if self.accounts else None
        self.save()

    @property
    def current(self):
        return self.data.get("current")

    @current.setter
    def current(self, label):
        self.data["current"] = label
        self.save()

    # settings
    def setting(self, key, default=None):
        return self.data["settings"].get(key, default)

    def set_setting(self, key, value):
        self.data["settings"][key] = value
        self.save()

    # what the app last uploaded for each model (used to warn before a reupload changes material names)
    def manifest(self, uid):
        return self.data.get("manifests", {}).get(uid)

    def save_manifest(self, uid, materials, files):
        import time
        self.data.setdefault("manifests", {})[uid] = {
            "materials": materials, "files": [os.path.basename(str(f)) for f in files][:50],
            "at": time.strftime("%Y-%m-%d %H:%M")}
        self.save()
