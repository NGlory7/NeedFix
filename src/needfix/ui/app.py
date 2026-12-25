"""Serves the repair screen.

The server listens to this computer only. Other pages in the same browser could still
send requests to it, so each one needs the token that only the address of the screen
contains, and must name this computer as its host.
"""

import secrets
import threading
import webbrowser
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from flask import Flask, Response, abort, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.serving import WSGIRequestHandler, make_server

from needfix import messages
from needfix.errors import NeedFixError
from needfix.formats import Outcome
from needfix.session import AnySession, StaleError

ADDRESS = "127.0.0.1"
_HOSTS = {ADDRESS, "localhost"}
_MOST_BYTES = 4096
_LONGEST_WAIT = 10.0
_MOST_BODY = 4096
_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src blob:; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
}

type Save = Callable[[bytes, bool], Path]
"""Writes the file and returns where it is. The flag allows to overwrite another file."""


def create_app(session: AnySession, token: str, save: Save, name: str) -> Flask:
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = _MOST_BODY
    saving = threading.Lock()

    @app.before_request
    def check() -> None:
        host = request.host.rsplit(":", 1)[0]
        if host not in _HOSTS:
            abort(403)
        if request.path.startswith("/api/"):
            given = request.headers.get("X-NeedFix-Token", "")
            if not secrets.compare_digest(given.encode(), token.encode()):
                abort(403)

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
        if isinstance(error, NeedFixError):
            return jsonify(error=str(error)), 400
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
        return jsonify(asdict(session.view()))

    @app.get("/")
    def page() -> str:
        return render_template("page.html", texts=messages.ui_texts(session.kind))

    @app.get("/api/start")
    def start() -> Response:
        texts = messages.ui_texts(session.kind)
        return jsonify(name=name, kind=session.kind, length=len(session.data), texts=texts)

    @app.get("/api/view")
    def current() -> Response:
        """The view at once, or with `after` as soon as there is a newer one."""
        after = number(request.args, "after", 0)
        return jsonify(asdict(session.wait(after, _LONGEST_WAIT)))

    @app.get("/api/bytes")
    def some_bytes() -> Response:
        first, count = (number(request.args, key) for key in ("start", "count"))
        if count > _MOST_BYTES:
            abort(400)
        content = session.data[first : first + count]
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
        content = session.picture(extra, top, rows, width, left, columns)
        return Response(content, mimetype="image/png")

    @app.post("/api/cut")
    def cut() -> Response:
        given = body()
        session.cut(number(given, "version"), number(given, "offset"), number(given, "length"))
        return view()

    @app.post("/api/look")
    def look() -> Response:
        given = body()
        column = number(given, "column") if "column" in given else None
        session.look_at(number(given, "version"), number(given, "row"), column)
        return view()

    @app.post("/api/put-back")
    def put_back() -> Response:
        given = body()
        session.put_back(number(given, "version"), number(given, "index"))
        return view()

    @app.post("/api/turn")
    def turn() -> Response:
        given = body()
        session.turn_to(number(given, "version"), number(given, "page"))
        return view()

    @app.post("/api/undo")
    def undo() -> Response:
        session.undo(number(body(), "version"))
        return view()

    @app.post("/api/save")
    def write() -> Response:
        force = body().get("force", False)
        if not isinstance(force, bool):
            abort(400)
        with saving:  # two at once would get in each other's way
            result = session.output()
            if result.outcome is Outcome.FAILED:
                raise NeedFixError(messages.NO_PICTURE)
            path = save(result.data, force)
        return jsonify(path=str(path), outcome=result.outcome)

    return app


class _Quiet(WSGIRequestHandler):
    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        """Requests are no news for the user."""


def serve(session: AnySession, save: Save, name: str, open_browser: bool) -> None:
    """Show the screen until the user stops the program."""
    token = secrets.token_urlsafe(32)
    app = create_app(session, token, save, name)
    server = make_server(ADDRESS, 0, app, threaded=True, request_handler=_Quiet)
    # Browsers do not send what is behind the # to any server.
    address = f"http://{ADDRESS}:{server.server_port}/#{token}"
    print(messages.serving(address), flush=True)
    session.start()
    try:
        if open_browser:
            webbrowser.open(address)
        server.serve_forever()
    finally:
        session.close()
        server.server_close()
