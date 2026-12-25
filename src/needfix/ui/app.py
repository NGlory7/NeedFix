"""Serves the repair screen.

The server listens to this computer only. Other pages in the same browser could still
send requests to it, so each one needs the token that only the address of the screen
contains, and must name this computer as its host.
"""

import secrets
import threading
import webbrowser
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from typing import Any

from flask import Flask, Response, abort, jsonify, render_template, request
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge
from werkzeug.serving import WSGIRequestHandler, make_server

from needfix import messages
from needfix.errors import NeedFixError
from needfix.extra import Extra, find_extra
from needfix.files import MAX_INPUT_BYTES
from needfix.formats import Outcome, RepairResult
from needfix.identify import FileType
from needfix.preview import preview
from needfix.repairing import preview_name
from needfix.session import StaleError
from needfix.ui.desk import Desk, Job, OtherFileError

ADDRESS = "127.0.0.1"
_HOSTS = {ADDRESS, "localhost"}
_MOST_BYTES = 4096
_LONGEST_WAIT = 10.0
_MOST_BODY = 4096
_LONGEST_NAME = 200
_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src blob:; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
}


def create_app(desk: Desk, token: str) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_INPUT_BYTES
    saving = threading.Lock()

    def shown_file() -> int | None:
        """The number of the file on the page that asks."""
        return request.headers.get("X-NeedFix-File", type=int)

    def job() -> Job:
        found = desk.now[1]
        if found is None:
            raise OtherFileError
        return found

    @app.before_request
    def check() -> None:
        host = request.host.rsplit(":", 1)[0]
        if host not in _HOSTS:
            abort(403)
        if request.path.startswith("/api/"):
            given = request.headers.get("X-NeedFix-Token", "")
            if not secrets.compare_digest(given.encode(), token.encode()):
                abort(403)
            # Another page may still show the file that was there before.
            shown = shown_file()
            if shown is not None and shown != desk.now[0]:
                raise OtherFileError
        if request.endpoint != "open_file":
            request.max_content_length = _MOST_BODY

    @app.after_request
    def protect(response: Response) -> Response:
        response.headers.update(_HEADERS)
        return response

    @app.errorhandler(Exception)
    def explain(error: Exception) -> tuple[Response, int]:
        if isinstance(error, StaleError):
            return jsonify(error=messages.STALE, reason="stale"), 409
        if isinstance(error, FileExistsError):
            return jsonify(error=messages.EXISTS, reason="exists"), 409
        if isinstance(error, OtherFileError):
            return jsonify(error=messages.OTHER_FILE, reason="other"), 409
        if isinstance(error, NeedFixError):
            return jsonify(error=str(error)), 400
        if isinstance(error, RequestEntityTooLarge):
            return jsonify(error=messages.dropped_too_large(MAX_INPUT_BYTES)), 413
        if isinstance(error, HTTPException):
            return jsonify(error=error.name), error.code or 500
        return jsonify(error=messages.UNEXPECTED), 500

    def number(source: Any, key: str, default: int | None = None) -> int:
        """A number from the query, where everything is text, or from a JSON body."""
        value = source.get(key, default)
        if source is request.args and isinstance(value, str):
            try:
                value = int(value)
            except ValueError:
                value = None
        if type(value) is not int or not 0 <= value < 2**53:
            abort(400)
        return value

    def body() -> dict[str, Any]:
        content = request.get_json()
        if not isinstance(content, dict):
            abort(400)
        return content

    def view() -> Response:
        return jsonify(asdict(job().session.view()))

    @app.get("/")
    def page() -> str:
        file, now = desk.now
        if now is None:
            return render_template("start.html", texts=messages.START_TEXTS, file=file)
        texts = messages.ui_texts(now.session.kind)
        return render_template("page.html", texts=texts, file=file)

    @app.post("/api/open")
    def open_file() -> Response:
        """Begin with a dropped file. The body is its content."""
        name = request.args.get("name", "").replace("\\", "/").rsplit("/", 1)[-1]
        name = name[:_LONGEST_NAME] or messages.NAMELESS
        desk.put(name, request.get_data(cache=False), shown_file())
        return jsonify(opened=True)

    @app.post("/api/close")
    def close() -> Response:
        """Go back to where another file can be dropped."""
        desk.clear(shown_file())
        return jsonify(closed=True)

    @app.get("/api/start")
    def start() -> Response:
        now = job()
        kind = now.session.kind
        return jsonify(
            name=now.name,
            kind=kind,
            length=len(now.session.data),
            texts=messages.ui_texts(kind),
            download=None if now.save else now.download,
        )

    @app.get("/api/view")
    def current() -> Response:
        """The view at once, or with `after` as soon as there is a newer one."""
        after = number(request.args, "after", 0)
        return jsonify(asdict(job().session.wait(after, _LONGEST_WAIT)))

    @app.get("/api/bytes")
    def some_bytes() -> Response:
        first, count = (number(request.args, key) for key in ("start", "count"))
        if count > _MOST_BYTES:
            abort(400)
        content = job().session.data[first : first + count]
        return Response(content, mimetype="application/octet-stream")

    @app.get("/api/picture")
    def picture() -> Response:
        args = request.args
        extra = None
        if "offset" in args or "length" in args:
            extra = number(args, "offset"), number(args, "length")
        rows, columns = (number(args, k) if k in args else None for k in ("rows", "columns"))
        width = max(1, number(args, "width", 1600))
        top, left = number(args, "top", 0), number(args, "left", 0)
        content = job().session.picture(extra, top, rows, width, left, columns)
        return Response(content, mimetype="image/png")

    @app.post("/api/cut")
    def cut() -> Response:
        given = body()
        job().session.cut(
            number(given, "version"), number(given, "offset"), number(given, "length")
        )
        return view()

    @app.post("/api/look")
    def look() -> Response:
        given = body()
        column = number(given, "column") if "column" in given else None
        job().session.look_at(number(given, "version"), number(given, "row"), column)
        return view()

    @app.post("/api/put-back")
    def put_back() -> Response:
        given = body()
        job().session.put_back(number(given, "version"), number(given, "index"))
        return view()

    @app.post("/api/turn")
    def turn() -> Response:
        given = body()
        job().session.turn_to(number(given, "version"), number(given, "page"))
        return view()

    @app.post("/api/undo")
    def undo() -> Response:
        job().session.undo(number(body(), "version"))
        return view()

    @app.post("/api/save")
    def write() -> Response:
        force = body().get("force", False)
        if not isinstance(force, bool):
            abort(400)
        now = job()
        if now.save is None:
            abort(400)
        with saving:  # two at once would get in each other's way
            result = finished(now)
            path = now.save(result.data, force)
        return jsonify(path=str(path), outcome=result.outcome)

    @app.get("/api/result")
    def result() -> Response:
        """The repaired file, for a download."""
        repaired = finished(job())
        response = Response(repaired.data, mimetype="application/octet-stream")
        response.headers["X-NeedFix-Outcome"] = str(repaired.outcome)
        return response

    def extra() -> tuple[Extra | None, str]:
        """What was hidden behind the end of the picture, and a name for it."""
        now = job()
        found = find_extra(now.session.data, now.session.output().edits)
        return found, f"{Path(now.name).stem}.extra.{found.suffix}" if found else ""

    @app.get("/api/extra")
    def about_extra() -> Response:
        found, name = extra()
        if found is None:
            return jsonify(text=None, name=None)
        return jsonify(text=messages.extra_on_page(found.suffix), name=name)

    @app.get("/api/extra/file")
    def extra_file() -> Response:
        found, _ = extra()
        if found is None:
            abort(404)
        return Response(found.data, mimetype="application/octet-stream")

    # The page asks for the name first and then for the file.
    kept_preview = lru_cache(maxsize=1)(preview)

    def shown() -> tuple[bytes | None, str | None]:
        """The part that can be seen if other programs refuse the result, and a name for it."""
        now = job()
        result = now.session.output()
        found = None
        if result.outcome is Outcome.PARTIAL:
            found = kept_preview(FileType(now.session.kind.lower()), result.data)
        return found, preview_name(Path(now.name).stem) if found else None

    @app.get("/api/preview")
    def about_preview() -> Response:
        return jsonify(name=shown()[1])

    @app.get("/api/preview/file")
    def preview_file() -> Response:
        found, _ = shown()
        if found is None:
            abort(404)
        return Response(found, mimetype="image/png")

    def finished(now: Job) -> RepairResult:
        found = now.session.output()
        if found.outcome is Outcome.FAILED:
            raise NeedFixError(messages.NO_PICTURE)
        return found

    return app


class _Quiet(WSGIRequestHandler):
    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        """Requests are no news for the user."""


def serve(desk: Desk, open_browser: bool) -> None:
    """Show the screen until the user stops the program."""
    token = secrets.token_urlsafe(32)
    app = create_app(desk, token)
    server = make_server(ADDRESS, 0, app, threaded=True, request_handler=_Quiet)
    # Browsers do not send what is behind the # to any server.
    address = f"http://{ADDRESS}:{server.server_port}/#{token}"
    print(messages.serving(address), flush=True)
    desk.start()
    try:
        if open_browser:
            webbrowser.open(address)
        server.serve_forever()
    finally:
        desk.clear()
        server.server_close()
