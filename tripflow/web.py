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

"""Local web UI: edit a config file in the browser and run it.

Only HTTP plumbing lives here; configuration goes through tripflow.config and
rendering through tripflow.pipeline."""

from __future__ import annotations

import contextlib
import importlib.resources
import json
import logging
import mimetypes
import multiprocessing
import os
import queue
import re
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from .config import (describe_configspec, load_config, read_config_values, read_user_settings,
                     user_settings_path, write_config, write_user_settings)
from .batch import exit_with_parent
from .pipeline import run

DEFAULT_PORT = 8765
# what the page may ask the system to open: a config names its output, and
# opening any other kind of file could run it
MEDIA_SUFFIXES = {".gif", ".jpg", ".jpeg", ".m4v", ".mkv", ".mov", ".mp4", ".pdf", ".png", ".svg", ".webm"}
FILE_MANAGER = {"darwin": "Finder", "win32": "Explorer"}.get(sys.platform)


def _show_file(path: Path, reveal: bool) -> None:
    """Open a file with the system's application for it, or (reveal) show it
    in the file manager."""
    if sys.platform == "win32":
        if reveal:
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)] if reveal else ["open", str(path)])
    else:  # no common way to select a file: show its folder
        subprocess.Popen(["xdg-open", str(path.parent if reveal else path)])


class _QueueLogHandler(logging.Handler):
    def __init__(self, events):
        super().__init__()
        self.events = events

    def emit(self, record):
        self.events.put({"type": "log", "level": record.levelname, "text": record.getMessage()})


def _worker(events, values: dict, config_path: Path, mode: str, draft: bool) -> None:
    """Body of the render process: a separate process so that a run can be
    cancelled, and so that matplotlib never runs in a server thread."""
    exit_with_parent()
    logging.basicConfig(level=logging.INFO, handlers=[_QueueLogHandler(events)], force=True)
    for library in ("matplotlib", "PIL"):  # their progress notes mean nothing to the page's reader
        logging.getLogger(library).setLevel(logging.WARNING)

    def progress(frame: int, total: int) -> None:
        if frame % max(1, total // 100) == 0 or frame == total - 1:
            events.put({"type": "progress", "done": frame + 1, "total": total})

    def started(name: str, position: int, count: int) -> None:
        events.put({"type": "trip", "name": name, "position": position, "count": count})

    def batch_progress(done: int, count: int, share: float) -> None:
        events.put({"type": "batch", "done": done, "count": count, "share": share})

    try:
        for output in run(load_config(values), config_path=config_path, snapshot=mode == "snapshot",
                          dry_run=mode == "check", progress=progress, started=started,
                          draft=draft, parallel=True, batch_progress=batch_progress):
            if output is not None:
                path = output.resolve()
                events.put({"type": "output", "path": str(path), "name": path.name,
                            "folder": path.parent.name, "size": path.stat().st_size})
        events.put({"type": "end", "ok": True})
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - reported to the browser
        events.put({"type": "log", "level": "ERROR", "text": str(exc) or type(exc).__name__})
        events.put({"type": "end", "ok": False})


class Job:
    """One render process and the events it has sent so far."""

    def __init__(self, job_id: int, values: dict, config_path: Path, mode: str, draft: bool):
        context = multiprocessing.get_context("spawn")
        self.id = job_id
        self.events: list[dict] = []
        self._queue = context.Queue()
        # not a daemon, which could not start the processes of a parallel run
        self.process = context.Process(target=_worker, args=(self._queue, values, config_path, mode, draft))
        self.process.start()

    def poll(self) -> bool:
        """Collect pending events; returns whether the run is still going."""
        alive = self.process.is_alive()
        while True:
            try:
                self.events.append(self._queue.get_nowait())
            except queue.Empty:
                break
        ended = any(e["type"] == "end" for e in self.events)
        if not alive and not ended:
            self.events.append({"type": "log", "level": "ERROR",
                                "text": f"render process stopped (exit code {self.process.exitcode})"})
            self.events.append({"type": "end", "ok": False})
        return alive and not ended

    def cancel(self) -> None:
        if self.poll():
            self.process.terminate()
            self.process.join()
            self.events.append({"type": "log", "level": "WARNING", "text": "cancelled"})
            self.events.append({"type": "end", "ok": False, "cancelled": True})


class App(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], workspace: Path):
        super().__init__(address, Handler)
        self.workspace = workspace.resolve()
        self.initial_config: str | None = None
        self.job: Job | None = None
        self.job_count = 0
        self.lock = threading.Lock()
        # the desktop application's dialogs of the system: (kind, folder, file name)
        # to the chosen path, or None. A browser can't tell a page where a file is.
        self.dialog: Callable[[str, str, str], str | None] | None = None

    def pick(self, kind: str, config: str) -> dict:
        """Let the user choose, starting from the folder of `config`: a config to
        "open" or to "save", or the "folder" of the outputs."""
        if self.dialog is None:
            raise SystemExit("no file dialog here")
        base = self.config_path(config).parent if config else self.workspace
        chosen = self.dialog(kind, str(base), Path(config).name if kind == "save" else "")
        if not chosen:
            return {}
        path = Path(chosen)
        if kind == "folder":
            if path.resolve().is_relative_to(base.resolve()):
                path = path.resolve().relative_to(base.resolve())
            text = "" if path == Path(".") else path.as_posix()
            return {"folder": text.replace("{", "{{").replace("}", "}}")}  # the output is a template
        if path.suffix == ".cfg":
            return {"folder": str(path.parent), "name": path.name}
        if kind == "open":
            raise SystemExit(f"not a config file: {path}")
        path = path.with_name(path.name + ".cfg")
        # the dialog asked about the name as typed, not about this one
        return {"folder": str(path.parent), "name": path.name, "exists": path.exists()}

    def save_config(self, values: dict, name: str, folder: str | None) -> dict:
        """Write a config: `name` in the workspace, or a file of `folder`, which
        becomes the workspace if it is outside."""
        if folder is None:
            write_config(values, self.config_path(name))
        else:
            path = Path(folder).resolve() / name
            if Path(name).name != name or path.suffix != ".cfg":
                raise SystemExit(f"not a config file name: {name}")
            if path.is_relative_to(self.workspace):
                name = path.relative_to(self.workspace).as_posix()
                write_config(values, self.config_path(name))
            else:
                self.check_idle()
                write_config(values, path)
                self.open_config(folder, name)
        return {"configs": self.configs(), "name": name, "workspace": str(self.workspace)}

    def check_idle(self) -> None:
        if self.job and self.job.poll():
            raise SystemExit("wait for the run to finish, or cancel it, before changing folder")

    def config_path(self, name: str) -> Path:
        # symlinks are deliberately not followed: a config linked from elsewhere
        # belongs to the workspace, and its geocode caches stay next to the link
        path = Path(os.path.normpath(self.workspace / name))
        if path.suffix != ".cfg" or not path.is_relative_to(self.workspace):
            raise SystemExit(f"config name must be a .cfg file inside {self.workspace}")
        return path

    def browse(self, folder: str | None) -> dict:
        """What a folder holds, for the page to pick a config anywhere on disk."""
        path = Path(os.path.abspath(Path(folder).expanduser())) if folder else self.workspace
        if not path.is_dir():
            raise SystemExit(f"{path} is not a folder")
        entries = sorted((p for p in path.iterdir() if not p.name.startswith(".")),
                         key=lambda p: p.name.lower())
        return {"folder": str(path), "parent": str(path.parent) if path.parent != path else None,
                "folders": [{"name": p.name, "path": str(p)} for p in entries if p.is_dir()],
                "configs": [p.name for p in entries if p.suffix == ".cfg" and p.is_file()]}

    def open_config(self, folder: str, name: str) -> None:
        """Move to the folder of a config, where its relative paths start."""
        self.check_idle()
        path = Path(folder).resolve()
        if Path(name).name != name or not name.endswith(".cfg") or not (path / name).is_file():
            raise SystemExit(f"no such config file: {path / name}")
        os.chdir(path)
        self.workspace, self.initial_config, self.job = path, name, None

    def configs(self) -> list[str]:
        found = [*self.workspace.glob("*.cfg"), *self.workspace.glob("*/*.cfg")]
        return sorted(p.relative_to(self.workspace).as_posix() for p in found)

    def outputs(self) -> set[str]:
        if self.job is None:
            return set()
        return {e["path"] for e in self.job.events if e["type"] == "output"}

    def handle_error(self, request, client_address):
        # browsers drop connections as they please, video downloads especially
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


class Handler(BaseHTTPRequestHandler):
    server: App

    def log_message(self, format, *args):  # keep the terminal quiet while polling
        pass

    def _send(self, body: bytes, content_type: str, status: int = 200, headers: dict | None = None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, status: int = 200):
        self._send(json.dumps(data).encode(), "application/json", status)

    def _trusted(self) -> bool:
        """Reject requests made by other web sites: a foreign Host (DNS
        rebinding) or, when writing, a foreign Origin or a form-style body."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if self.headers.get("Host") not in hosts:
            return False
        if self.command == "GET":
            return True
        origin = self.headers.get("Origin")
        return (self.headers.get_content_type() == "application/json"
                and (origin is None or urlsplit(origin).netloc in hosts))

    def _dispatch(self, route, lock: bool = True):
        if not self._trusted():
            return self._json({"error": "forbidden"}, 403)
        try:
            with self.server.lock if lock else contextlib.nullcontext():
                reply = route()
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - reported to the browser
            return self._json({"error": str(exc)}, 400)
        if reply is not None:
            self._json(reply)

    def do_GET(self):
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        app = self.server
        if url.path == "/" and self._trusted():
            page = importlib.resources.files("tripflow") / "static" / "index.html"
            return self._send(page.read_bytes(), "text/html; charset=utf-8")
        if url.path == "/output" and self._trusted():
            return self._send_output(query.get("path", ""))

        def route():
            if url.path == "/api/init":
                return {"spec": describe_configspec(), "configs": app.configs(),
                        "workspace": str(app.workspace), "job": app.job and app.job.id,
                        "open": app.initial_config, "file_manager": FILE_MANAGER,
                        "dialogs": app.dialog is not None}
            if url.path == "/api/browse":
                return app.browse(query.get("folder"))
            if url.path == "/api/config":
                return {"values": read_config_values(app.config_path(query["name"]))}
            if url.path == "/api/settings":
                return {"values": read_user_settings(), "path": str(user_settings_path())}
            if url.path == "/api/job" and app.job:
                running = app.job.poll()
                return {"id": app.job.id, "running": running,
                        "events": app.job.events[int(query.get("since", 0)):]}
            raise SystemExit("not found")

        self._dispatch(route)

    def do_POST(self):
        app = self.server
        path = urlsplit(self.path).path

        def route():
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if path == "/api/config":
                return app.save_config(body["values"], body["name"], body.get("folder"))
            if path == "/api/dialog":
                return app.pick(body["kind"], body.get("config", ""))
            if path == "/api/open":
                app.open_config(body["folder"], body["name"])
                return {"configs": app.configs(), "workspace": str(app.workspace)}
            if path == "/api/settings":
                write_user_settings(body["values"])
                return {}
            if path == "/api/run":
                if app.job and app.job.poll():
                    raise SystemExit("a run is already in progress")
                config_path = app.config_path(body["name"])
                load_config(body["values"])  # fail now on an invalid config
                app.job_count += 1
                app.job = Job(app.job_count, body["values"], config_path, body["mode"],
                              bool(body.get("draft")))
                return {"id": app.job.id}
            if path == "/api/show":
                output = Path(body["path"])
                if body["path"] not in app.outputs() or output.suffix.lower() not in MEDIA_SUFFIXES:
                    raise SystemExit(f"not a file of this run: {output}")
                if not output.is_file():
                    raise SystemExit(f"{output} is no longer there")
                _show_file(output, bool(body.get("reveal")))
                return {}
            if path == "/api/cancel":
                if app.job:
                    app.job.cancel()
                return {}
            if path == "/api/quit":
                if app.job:
                    app.job.cancel()
                self._json({})  # answer before the server stops
                threading.Thread(target=app.shutdown).start()
                return None
            raise SystemExit("not found")

        # a dialog waits for the user: the page's other requests must not
        self._dispatch(route, lock=path != "/api/dialog")

    def _send_output(self, path: str):
        """Serve a file written by the current run, with the byte-range
        support browsers need to seek in a video."""
        if path not in self.server.outputs():
            return self._json({"error": "not found"}, 404)
        data = Path(path).read_bytes()
        content_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        if not match:
            return self._send(data, content_type, headers={"Accept-Ranges": "bytes"})
        start = int(match[1])
        end = min(int(match[2] or len(data) - 1), len(data) - 1)
        self._send(data[start:end + 1], content_type, 206,
                   {"Accept-Ranges": "bytes", "Content-Range": f"bytes {start}-{end}/{len(data)}"})


def serve(folder: Path | None = None, config: Path | None = None, port: int = DEFAULT_PORT,
          open_browser: bool = True) -> None:
    """Run the web interface until Ctrl+C or its Quit button.

    `folder` holds the .cfg files and is where their relative paths start; it
    defaults to the folder of `config` (the file to open first), else to the
    current one."""
    if folder is None:
        folder = config.parent if config else Path(".")
    if not folder.is_dir():
        raise SystemExit(f"{folder} is not a folder")
    if config:
        if not config.is_file():
            raise SystemExit(f"could not read config file {config}")
        config = Path(os.path.abspath(config))  # before leaving the current folder
    os.chdir(folder)
    app = App(("127.0.0.1", port), Path.cwd())
    if config:
        name = Path(os.path.relpath(config)).as_posix()
        app.config_path(name)  # refuse a file the interface could not handle
        app.initial_config = name
    url = f"http://127.0.0.1:{app.server_address[1]}/"
    print(f"tripflow web interface on {url} (Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        app.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if app.job:
            app.job.cancel()
        app.server_close()
