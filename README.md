# Sketchfab Tools

Batch tools for Sketchfab and photogrammetry photo sets (RealityScan / Postshot).

| Page | What it does |
| --- | --- |
| Models | All models and drafts as a thumbnail grid (like your Sketchfab profile) or a list. Search, filter, sort (newest, oldest, name, most viewed, drafts expiring). Double-click or "View 3D" opens the 3D viewer. Multi-select to publish, rename, edit description/tags, delete. "More" has thumbnails, CSV export and the viewer login. |
| Upload | Batch upload from a folder (each file or each subfolder = one model). OBJs are zipped with MTL + textures. Uploads as drafts by default. "Preview 3D" (or double-click) shows the local file offline before uploading. "Add textures…" bundles extra images, "Remove from list" (or Delete) drops items before uploading. |
| Transfers | Every upload and reupload: packing, upload progress (%/MB), then Sketchfab's processing (queued → processing → done, or failed with Sketchfab's error). Processing is watched in the background so the app stays usable; finished models get their new thumbnail and face count. The sidebar shows how many are running. |
| Publish drafts | Publishes oldest drafts first until the monthly credits run out; shows how many expire soon. |
| Photos | Batch rename with preview and undo (RAW+JPG pairs, masks and .xmp follow their photo) and a blur check. |
| Masks | rembg/BiRefNet masks with Postshot or RealityScan naming, run in your own CUDA-enabled Python. |
| Accounts | Several Sketchfab accounts; tokens encrypted with Windows DPAPI. |
| Settings | Updates from GitHub, interface size, data folder. |
| Add-ons | Install extra pages that only exist on your PC. |

## One-time GitHub setup
1. Create a new repository on GitHub (e.g. `sketchfab-tools`, public).
2. In this folder:
   ```
   git init
   git add .
   git commit -m "Sketchfab Tools 1.1.0"
   git branch -M main
   git remote add origin https://github.com/LazarC11/sketchfab-tools.git
   git push -u origin main
   ```
3. In `version.py` set `GITHUB_REPO = "LazarC11/sketchfab-tools"` (already set) (or type it in the app under Settings → Updates).

## Releasing a new version
1. Raise `__version__` in `version.py` (e.g. `"1.2.0"`).
2. Commit and push to `main`.

GitHub Actions (`.github/workflows/release.yml`) sees the new number, builds `SketchfabTools.exe` on Windows,
checks it starts, runs the 3D viewer self-test, and publishes release `v1.2.0` with the exe attached.
Pushes that don't change the number don't build anything. Every installed copy shows an "Update now" banner
on its next start (or via Settings → Check now); updating swaps the exe in place (old one kept as
`SketchfabTools.exe.bak`) and restarts.

## Adding a new tool
1. Copy `ui/pages/_template.py` to `ui/pages/my_tool.py` and fill in `build()`.
2. Add it to `PAGES` in `ui/pages/__init__.py`.
3. Release as above.

Long-running work goes through `self.app.run_task(title, fn)`: `fn(ctx)` runs in the background and can call
`ctx.log()`, `ctx.progress(done, total, text)` and check `ctx.cancelled()`.

## Add-ons
An add-on is a single `.py` file that adds a page to the sidebar without being part of this repository. Write it like
a normal page (`ui/pages/_template.py`), then use Add-ons → **Install add-on…**. Files are copied to
`%APPDATA%\SketchfabTools\addons` and stay there through app updates; installing a file with the same name replaces it (after a restart).
The exe only bundles the packages in `requirements.txt` and the standard modules the app or `core/addons.py` imports.
Add-ons run with the app's full rights: only install files you trust.

## Building locally
`build.bat` makes `dist\SketchfabTools.exe`; `run.bat` runs from source.

## Reupload (new mesh or texture for an existing model)
Models → **Reupload…**. Select one model and pick a file, or pick a folder and files are matched to models by
name (`Glava 1.obj` → "Glava 1"). URL, views, likes and 3D settings stay; reuploads don't use credits; drafts
stay drafts. Settings are kept per material name, so the table warns when a file's material names differ from
what the app last uploaded for that model. "Preview 3D" shows the new version before sending.
A reupload through the API goes live as soon as Sketchfab has processed it (no "Check Model" step);
if processing fails, Sketchfab keeps the previous version. Follow it on the Transfers page.
**Files…** takes the model and its texture(s) together (Ctrl-click both); they're zipped into one upload.
For OBJ the MTL inside the zip is pointed at the new texture (your file on disk isn't changed) and the
material name stays, so 3D settings are kept. An OBJ without an MTL gets one, plus the `mtllib` line, inside
the zip. **Add textures…** adds images to any row; **Remove** (or the Delete key) takes rows off the list.
Sketchfab always needs the model file, even when only the texture changed.

## 3D viewer
- One viewer window that follows your selection (Edge WebView2, built into Windows 10/11).
- Published models use Sketchfab's embed viewer. Drafts can't be embedded, so they open the model page:
  log in once via Models → More → "Log in to Sketchfab in the viewer"; the login is remembered.
- Local files (OBJ+MTL+textures, GLB/GLTF, FBX, STL, PLY) are previewed offline with a bundled three.js
  viewer: texture/wireframe toggles, Z-up fix, triangle and vertex counts.
- Lighting, materials and the thumbnail still have to be set in Sketchfab's 3D editor (not in the API).

## Notes
- Keep the exe somewhere you can write to (Desktop, Documents, `C:\Tools`), not Program Files, so it can update itself.
- Windows SmartScreen may warn the first time because the exe isn't code-signed: More info → Run anyway.
- Masks need `pip install "rembg[gpu,cli]"` in the Python set on the Masks page.
- Custom thumbnails can't be set through Sketchfab's API; the app downloads the current ones.
