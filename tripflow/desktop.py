# Copyright 2026 Stephane Raynaud
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Desktop application: the web interface in a window of its own.

`python -m tripflow.desktop [FOLDER]`, and the entry point of the packaged
app (see packaging/)."""

from __future__ import annotations

import importlib.resources
import multiprocessing
import os
import shutil
import sys
import threading
from pathlib import Path

from platformdirs import user_cache_dir, user_documents_dir

from .web import App


def default_workspace() -> Path:
    """Documents/tripflow, with a starter config when it has none."""
    folder = Path(user_documents_dir()) / "tripflow"
    folder.mkdir(parents=True, exist_ok=True)
    if not any(folder.glob("*.cfg")) and not any(folder.glob("*/*.cfg")):
        template = importlib.resources.files("tripflow") / "example.cfg"
        shutil.copy(str(template), folder / "tripflow.cfg")
    return folder


def keep_font_cache() -> None:
    """A packaged app gives each of its processes a new, temporary matplotlib
    folder, where the list of fonts is built again, which takes many seconds:
    use one that stays."""
    if getattr(sys, "frozen", False):
        os.environ["MPLCONFIGDIR"] = str(Path(user_cache_dir("tripflow", appauthor=False)) / "matplotlib")


def unblock_files(folder: Path) -> None:
    """Windows marks the files extracted from a downloaded zip, and .NET, which
    draws the window, then refuses to load the marked DLLs: remove the mark."""
    for dll in folder.rglob("*.dll"):
        try:
            os.remove(f"{dll}:Zone.Identifier")  # where NTFS keeps the mark
        except OSError:
            pass  # not marked, or a folder that can't be written


def main(argv: list[str] | None = None) -> None:
    keep_font_cache()  # first, for the render processes too
    if getattr(sys, "frozen", False) and sys.platform == "win32":
        unblock_files(Path(sys._MEIPASS))  # before the window loads .NET
    multiprocessing.freeze_support()  # the render process of a packaged app starts here
    # a windowed Windows executable has no console to write to
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    # the OpenSSL of a packaged macOS app looks for certificates where the Python that
    # built it keeps them: give it the bundled ones; the render process inherits this
    if sys.platform == "darwin" and getattr(sys, "frozen", False):
        import certifi

        os.environ.setdefault("SSL_CERT_FILE", certifi.where())

    import webview

    args = sys.argv[1:] if argv is None else argv
    folder = Path(args[0]) if args else default_workspace()
    if not folder.is_dir():
        raise SystemExit(f"{folder} is not a folder")
    os.chdir(folder)  # relative paths in a config start there

    app = App(("127.0.0.1", 0), Path.cwd())  # any free port
    window = webview.create_window("tripflow", f"http://127.0.0.1:{app.server_address[1]}/",
                                   width=1200, height=850, confirm_close=True)

    def dialog(kind: str, folder: str, name: str) -> str | None:
        kinds = {"open": webview.FileDialog.OPEN, "save": webview.FileDialog.SAVE,
                 "folder": webview.FileDialog.FOLDER}
        chosen = window.create_file_dialog(
            kinds[kind], directory=folder, save_filename=name,
            file_types=() if kind == "folder" else ("Config files (*.cfg)", "All files (*.*)"))
        # a path or a sequence of them, depending on the system
        return chosen if chosen is None or isinstance(chosen, str) else next(iter(chosen), None)

    app.dialog = dialog

    def serve() -> None:
        app.serve_forever()  # returns on the page's Quit button, or below
        if not closed.is_set():
            window.destroy()

    closed = threading.Event()
    window.events.closed += closed.set
    server = threading.Thread(target=serve, daemon=True)
    server.start()
    try:
        webview.start()  # until the window is closed
    finally:
        closed.set()
        if app.job:
            app.job.cancel()
        app.shutdown()
        server.join()
        app.server_close()


if __name__ == "__main__":
    main()
