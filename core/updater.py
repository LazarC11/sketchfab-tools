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


def replace_and_restart(new_exe):
    """Start the downloaded exe in 'finish update' mode and let the caller quit.

    The new exe waits for this app (and PyInstaller's launcher process) to exit, keeps the old
    exe as .bak, copies itself over it and starts it. No PowerShell/batch helper involved:
    hidden encoded PowerShell is exactly what antivirus blocks."""
    args = [new_exe, "--finish-update", update_target(), str(os.getpid()), str(os.getppid())]
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(args, creationflags=flags if sys.platform == "win32" else 0, close_fds=True,
                     cwd=os.path.dirname(new_exe))
    return args


def _log(msg):
    try:
        from core.accounts import config_dir
        import time
        with open(config_dir() / "update.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def _wait_pid(pid, timeout=60):
    if pid <= 0:
        return True
    if sys.platform == "win32":
        import ctypes
        SYNCHRONIZE = 0x00100000
        h = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, pid)
        if not h:
            return True          # already gone
        try:
            return ctypes.windll.kernel32.WaitForSingleObject(h, int(timeout * 1000)) == 0
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    import time
    end = time.time() + timeout
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.2)
    return False


def finish_update(argv):
    """Runs inside the NEW exe: --finish-update <target exe> <app pid> <launcher pid> [--no-launch] [--source F]"""
    import shutil
    import time
    i = argv.index("--finish-update")
    target, pids = argv[i + 1], [int(x) for x in argv[i + 2:i + 4]]
    source = argv[argv.index("--source") + 1] if "--source" in argv else sys.executable
    _log(f"finish-update: {source} -> {target}, waiting for {pids}")
    for pid in pids:
        if not _wait_pid(pid):
            _log(f"  process {pid} still running after 60 s, trying anyway")
    time.sleep(0.5)
    backup = target + ".bak"
    ok = False
    for attempt in range(60):            # antivirus or the old launcher can hold the file briefly
        try:
            if os.path.exists(target):
                os.replace(target, backup)
            shutil.copy2(source, target)
            ok = True
            break
        except OSError as e:
            if attempt in (0, 10, 30):
                _log(f"  attempt {attempt + 1}: {e}")
            if not os.path.exists(target) and os.path.exists(backup):
                try:
                    os.replace(backup, target)   # put the old one back before retrying
                except OSError:
                    pass
            time.sleep(0.5)
    _log("  replaced" if ok else "  FAILED to replace - starting the old version")
    if ok:
        try:
            from core.accounts import config_dir
            import json
            (config_dir() / "updated.json").write_text(json.dumps({"from": target}), encoding="utf-8")
        except Exception:
            pass
    if "--no-launch" not in argv:
        try:
            flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0
            subprocess.Popen([target], cwd=os.path.dirname(target), creationflags=flags, close_fds=True)
            _log("  started " + target)
        except OSError as e:
            _log(f"  could not start {target}: {e}")
    return 0 if ok else 1


def download_dir():
    d = os.path.join(tempfile.gettempdir(), "SketchfabTools_update")
    os.makedirs(d, exist_ok=True)
    return d
