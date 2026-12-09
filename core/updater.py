"""Self-update from GitHub Releases.

Flow: GitHub Actions builds SketchfabTools.exe when you push a tag like v1.2.0 and
attaches it to a release. The app asks the GitHub API for the latest release, and if
it's newer, downloads the .exe and swaps itself (Windows, built exe only).
"""

import base64
import os
import re
import subprocess
import sys
import tempfile

import requests

GITHUB_API = "https://api.github.com"


def parse_version(v):
    nums = [int(x) for x in re.findall(r"\d+", v or "")][:3]
    return tuple(nums + [0] * (3 - len(nums)))


def is_newer(latest, current):
    return parse_version(latest) > parse_version(current)


def latest_release(repo, timeout=15):
    """Returns dict(version, tag, notes, page, asset_url, asset_name, size) or None if no release."""
    repo = (repo or "").strip().strip("/")
    if repo.startswith("http"):
        repo = "/".join(repo.rstrip("/").split("/")[-2:])
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        raise ValueError("GitHub repository must look like owner/repo")
    r = requests.get(f"{GITHUB_API}/repos/{repo}/releases/latest",
                     headers={"Accept": "application/vnd.github+json", "User-Agent": "SketchfabTools"},
                     timeout=timeout)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    d = r.json()
    exe = next((a for a in d.get("assets", []) if a.get("name", "").lower().endswith(".exe")), None)
    return {
        "version": d.get("tag_name", "").lstrip("vV"),
        "tag": d.get("tag_name", ""),
        "notes": (d.get("body") or "").strip(),
        "page": d.get("html_url"),
        "asset_url": exe.get("browser_download_url") if exe else None,
        "asset_name": exe.get("name") if exe else None,
        "size": exe.get("size") if exe else None,
    }


def download(url, dest, progress=None, cancelled=lambda: False):
    with requests.get(url, stream=True, timeout=(15, 120), headers={"User-Agent": "SketchfabTools"}) as r:
        r.raise_for_status()
        total = int(r.headers.get("Content-Length", 0))
        done = 0
        tmp = dest + ".part"
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1024 * 256):
                if cancelled():
                    raise InterruptedError("cancelled")
                f.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if total and done != total:
            raise IOError(f"download incomplete ({done}/{total} bytes)")
    os.replace(tmp, dest)
    with open(dest, "rb") as f:
        if f.read(2) != b"MZ":
            raise IOError("downloaded file is not a Windows executable")
    return dest


def can_self_update():
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def update_target():
    return sys.executable  # path of the running .exe when frozen


def _ps_quote(s):
    return "'" + s.replace("'", "''") + "'"


def replace_and_restart(new_exe):
    """Start a hidden PowerShell that waits for this app to exit, swaps the exe
    (keeping a .bak of the old one) and starts the new version. Caller must quit the app."""
    cur = update_target()
    script = (
        f"$p={os.getpid()}; Wait-Process -Id $p -ErrorAction SilentlyContinue; "
        f"$cur={_ps_quote(cur)}; $new={_ps_quote(new_exe)}; "
        "Copy-Item -LiteralPath $cur -Destination ($cur + '.bak') -Force -ErrorAction SilentlyContinue; "
        "for($i=0;$i -lt 40;$i++){ try { Move-Item -LiteralPath $new -Destination $cur -Force -ErrorAction Stop; break }"
        " catch { Start-Sleep -Milliseconds 500 } }; "
        "Start-Process -FilePath $cur"
    )
    enc = base64.b64encode(script.encode("utf-16-le")).decode()
    flags = 0x08000000 | 0x00000008  # CREATE_NO_WINDOW | DETACHED_PROCESS
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                      "-EncodedCommand", enc], creationflags=flags, close_fds=True)
    return script


def download_dir():
    d = os.path.join(tempfile.gettempdir(), "SketchfabTools_update")
    os.makedirs(d, exist_ok=True)
    return d
