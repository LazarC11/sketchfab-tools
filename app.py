"""Sketchfab Tools - entry point. The window lives in ui/shell.py, each tool in ui/pages/.

The same exe also runs the 3D viewer window (--viewer) as a separate process."""

import sys

if __name__ == "__main__":
    if "--finish-update" in sys.argv:
        from core.updater import finish_update
        sys.exit(finish_update(sys.argv))
    elif "--viewer" in sys.argv:
        from ui.viewer_window import main
        main(sys.argv)
    elif "--viewer-selftest" in sys.argv:
        from ui.viewer_window import selftest
        selftest(sys.argv)
    else:
        from ui.shell import App
        App().mainloop()
