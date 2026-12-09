"""The 3D viewer window. Runs as its own process (pywebview / Edge WebView2) so it never
blocks the main app. It polls the app's local server for what to show, so one window
follows whatever you select. Sketchfab login is remembered between sessions."""

import json
import sys
import threading
import time
import urllib.request


def _get_state(control):
    with urllib.request.urlopen(control + "/state", timeout=3) as r:
        return json.loads(r.read().decode())


def _bring_to_front(win):
    """Windows keeps new/background windows behind the app you clicked in; pin on top briefly."""
    try:
        win.restore()
    except Exception:
        pass
    try:
        win.on_top = True
        time.sleep(0.4)
        win.on_top = False
    except Exception:
        pass


def main(argv):
    import os
    import traceback
    print(f"viewer starting: python {sys.version.split()[0]}, frozen={getattr(sys, 'frozen', False)}", flush=True)
    try:
        import webview
    except Exception:
        print("ERROR: could not import pywebview\n" + traceback.format_exc(), flush=True)
        sys.exit(3)

    def arg(name, default=None):
        return argv[argv.index(name) + 1] if name in argv else default

    control = arg("--control")
    storage = arg("--storage")
    state = _get_state(control)
    print(f"opening: {state.get('url')}", flush=True)
    win = webview.create_window(state.get("title") or "Viewer", state.get("url") or "about:blank",
                                width=1200, height=820, background_color="#141519", text_select=False)

    closed = threading.Event()
    try:
        win.events.closed += lambda: closed.set()
    except Exception:
        pass

    def poll():
        _bring_to_front(win)
        seq, fails = state["seq"], 0
        while not closed.is_set():
            time.sleep(0.4)
            if closed.is_set():
                break
            try:
                s = _get_state(control)
                fails = 0
            except Exception:
                fails += 1
                if fails > 10:          # app is gone
                    win.destroy()
                    return
                continue
            if s.get("close"):
                win.destroy()
                return
            if s["seq"] != seq:
                seq = s["seq"]
                try:
                    print(f"opening: {s['url']}", flush=True)
                    win.load_url(s["url"])
                    win.set_title(s.get("title") or "Viewer")
                    if s.get("focus"):
                        _bring_to_front(win)
                except Exception:
                    print(traceback.format_exc(), flush=True)

    try:
        webview.start(poll, private_mode=False, storage_path=storage)
    except Exception:
        print("ERROR: the viewer window could not start\n" + traceback.format_exc(), flush=True)
        os._exit(4)
    # Window closed: end the process right away. The poll thread is a normal (non-daemon)
    # thread, so without this the process would linger with no window and the app would
    # think the viewer is still open.
    print("viewer closed", flush=True)
    os._exit(0)


def selftest(argv):
    """CI check: open the bundled viewer on a generated cube and confirm three.js rendered it."""
    import os
    import tempfile

    import webview

    from core.local_server import LocalServer
    from ui.shell import BASE_DIR

    d = tempfile.mkdtemp()
    obj = os.path.join(d, "cube.obj")
    v = [(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)]
    faces = [(1, 3, 4, 2), (5, 6, 8, 7), (1, 2, 6, 5), (3, 7, 8, 4), (1, 5, 7, 3), (2, 4, 8, 6)]
    with open(obj, "w") as f:
        f.writelines(f"v {a} {b} {c}\n" for a, b, c in v)
        f.writelines(f"f {a} {b} {c} {e}\n" for a, b, c, e in faces)
    srv = LocalServer(BASE_DIR / "ui" / "viewer").start()
    win = webview.create_window("selftest", srv.preview_url(obj, "cube"), width=640, height=480)
    result = {"ok": False}

    def check():
        for _ in range(60):
            time.sleep(0.5)
            try:
                if win.evaluate_js("window.__loaded === true"):
                    result["ok"] = True
                    result["stats"] = win.evaluate_js("JSON.stringify(window.__stats)")
                    break
                err = win.evaluate_js("window.__error || ''")
                if err:
                    result["error"] = err
                    break
            except Exception as e:
                result["error"] = str(e)
        win.destroy()

    webview.start(check, private_mode=True)
    print(json.dumps(result), flush=True)
    sys.exit(0 if result["ok"] else 1)
