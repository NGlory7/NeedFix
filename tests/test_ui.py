import _thread
import io
import json
import multiprocessing
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
from importlib import resources

import pytest
from gifs import animation
from images import bmp, gif, jpeg_photo, photo, png, png_of_kind
from PIL import Image

from needfix import messages
from needfix.cli import main
from needfix.errors import NeedFixError
from needfix.identify import FileType
from needfix.screens import open_session
from needfix.session import Phase

flask = pytest.importorskip("flask")

from needfix.ui.app import create_app  # noqa: E402
from needfix.ui.desk import Desk, Job, OtherFileError  # noqa: E402

TOKEN = "t" * 43
KEY = {"X-NeedFix-Token": TOKEN}
GETS = [
    "/api/start",
    "/api/view",
    "/api/bytes?start=0&count=16",
    "/api/picture",
    "/api/result",
    "/api/extra",
    "/api/extra/file",
    "/api/preview",
    "/api/preview/file",
]
POSTS = ["/api/cut", "/api/look", "/api/put-back", "/api/turn", "/api/undo", "/api/save"]


def damaged(original, offsets=(2000, 2500, 3000, 3500, 4000)):
    junk = []
    for index, offset in enumerate(offsets):
        junk.append((offset + 9 * index, 9))
    data = original
    for offset, length in junk:
        data = data[:offset] + bytes(range(100, 100 + length)) + data[offset:]
    return data, junk


class Screen:
    """What a browser would do."""

    def __init__(self, data, tmp_path, budget=0.1, file_type=FileType.PNG):
        self.output = tmp_path / "a.fixed.png"
        self.session = open_session(file_type, data, budget, 1)

        def save(content, force):
            if self.output.exists() and not force:
                raise FileExistsError
            self.output.write_bytes(content)
            return self.output

        def open_dropped(name, content):
            if content[:1] != data[:1]:
                raise NeedFixError("Bu dosya tanınmadı.")
            session = open_session(file_type, content, budget, 1)
            return Job(session, name, download=f"{name}.fixed.png")

        self.desk = Desk(open_dropped, Job(self.session, "a.bin", save))
        self.desk.start()
        self.app = create_app(self.desk, TOKEN)
        self.client = self.app.test_client()

    def get(self, path, **options):
        return self.client.get(path, headers=KEY, base_url="http://127.0.0.1:5000", **options)

    def post(self, path, **body):
        return self.client.post(path, json=body, headers=KEY, base_url="http://127.0.0.1:5000")

    def view(self):
        view = self.get("/api/view").get_json()
        while view["phase"] == Phase.WORKING:
            view = self.get(f"/api/view?after={view['version']}").get_json()
        return view


@pytest.fixture
def screen(tmp_path):
    data, junk = damaged(png_of_kind("sixteen-bit"))
    screen = Screen(data, tmp_path)
    screen.data, screen.junk = data, junk
    yield screen
    screen.session.close()


JUNK = 9000, b"\x91\x02\x5b\x77\x31\xa8\x4c\x10\x66"


@pytest.fixture
def jpeg_screen(tmp_path):
    original = jpeg_photo(480, 360)
    place, junk = JUNK
    screen = Screen(original[:place] + junk + original[place:], tmp_path, 0.05, FileType.JPEG)
    screen.original, screen.data = original, original[:place] + junk + original[place:]
    yield screen
    screen.session.close()


def test_a_whole_jpeg_repair(jpeg_screen):
    screen = jpeg_screen
    start = screen.get("/api/start").get_json()
    assert start["kind"] == "JPEG" and start["length"] == len(screen.data)
    view = screen.view()
    assert view["units_over"] != 0 and view["can_guess"] and view["unit"] == [8, 8]
    place, junk = JUNK
    row, column = 200, 100
    answer = screen.post("/api/look", version=view["version"], row=row, column=column)
    assert answer.status_code == 200
    view = screen.view()
    assert view["broken_row"] == 200 and view["broken_column"] == 96
    body = {"offset": place, "length": len(junk)}
    assert screen.post("/api/cut", version=view["version"], **body).status_code == 200
    view = screen.view()
    assert view["phase"] == "check" and view["units_over"] == 0
    assert [(cut["offset"], cut["length"], cut["by"]) for cut in view["cuts"]] == [
        (place, len(junk), "person")
    ]
    saved = screen.post("/api/save", force=False).get_json()
    assert saved["outcome"] == "opens" and screen.output.read_bytes() == screen.original


def test_look_needs_a_valid_place(jpeg_screen):
    version = jpeg_screen.view()["version"]
    for place in ({"column": -1}, {"column": "4"}, {"column": 480}, {"column": 1.5}):
        answer = jpeg_screen.post("/api/look", version=version, row=5, **place)
        assert answer.status_code == 400
    assert jpeg_screen.post("/api/look", version=version, row=360).status_code == 400
    assert jpeg_screen.post("/api/look", version=version, row=5).status_code == 200


def test_part_of_the_picture(jpeg_screen):
    jpeg_screen.view()
    place, junk = JUNK
    query = f"offset={place}&length={len(junk)}&left=40&top=80&columns=160&rows=64&width=480"
    answer = jpeg_screen.get("/api/picture?" + query)
    picture = Image.open(io.BytesIO(answer.data)).convert("RGB")
    right = Image.open(io.BytesIO(jpeg_screen.original)).convert("RGB")
    assert picture.tobytes() == right.crop((40, 80, 200, 144)).tobytes()
    assert jpeg_screen.get("/api/picture?left=x").status_code == 400


def test_ui_opens_a_jpeg_file(tmp_path, monkeypatch):
    source = tmp_path / "a.bin"
    source.write_bytes(jpeg_photo(64, 48))
    calls = []
    monkeypatch.setattr("needfix.ui.app.serve", lambda *args: calls.append(args))
    assert main(["ui", str(source), "--no-browser"]) == 0
    desk, open_browser = calls[0]
    job = desk.now[1]
    assert job.session.kind == "JPEG" and job.name == "a.bin" and not open_browser
    assert job.save(b"new", False) == (tmp_path / "a.fixed.jpg").resolve()


@pytest.mark.parametrize(("make", "suffix"), [(gif, "gif"), (bmp, "bmp")])
def test_ui_opens_gif_and_bmp_files(tmp_path, monkeypatch, make, suffix):
    source = tmp_path / "a.bin"
    source.write_bytes(make())
    calls = []
    monkeypatch.setattr("needfix.ui.app.serve", lambda *args: calls.append(args))
    assert main(["ui", str(source), "--no-browser"]) == 0
    job = calls[0][0].now[1]
    assert job.session.kind == suffix.upper()
    assert job.save(b"new", False) == (tmp_path / f"a.fixed.{suffix}").resolve()


def test_pictures_of_an_animation(tmp_path):
    original = animation(3, 100, 80)
    place = original.index(b"\x21\xf9\x04", 300) + 500
    data = original[:place] + b"\x91\x02\x5b\x77\x31" + original[place:]
    screen = Screen(data, tmp_path, 10, FileType.GIF)
    try:
        view = screen.view()
        assert view["page"][1] == 3 and view["phase"] == Phase.CHECK and view["unit"] == [8, 8]
        answer = screen.post("/api/turn", version=view["version"], page=2)
        assert answer.status_code == 200
        view = screen.view()
        assert view["page"] == [2, 3]
        for page in (3, -1, "1", None):
            answer = screen.post("/api/turn", version=view["version"], page=page)
            assert answer.status_code == 400
        assert screen.post("/api/turn", version=1, page=0).status_code == 409
        assert screen.post("/api/save", force=False).get_json()["outcome"] == "opens"
        assert len(screen.output.read_bytes()) == len(original)
    finally:
        screen.session.close()


def test_other_types_have_no_pictures_to_turn_to(screen):
    view = screen.view()
    assert view["page"] is None
    answer = screen.post("/api/turn", version=view["version"], page=0)
    assert answer.status_code == 400 and "kare" in answer.get_json()["error"]


def test_texts_fit_the_type_of_the_file():
    texts = {kind: messages.ui_texts(kind) for kind in ("PNG", "JPEG", "GIF", "BMP")}
    assert texts["PNG"] == texts["JPEG"] == messages.UI_TEXTS
    for kind, of_kind in texts.items():
        assert of_kind.keys() == messages.UI_TEXTS.keys()
        assert ("JPEG" in " ".join(of_kind[k] for k in ("check_about", "ask_about_spot"))) is (
            kind in ("PNG", "JPEG")
        )
        assert (kind if kind != "PNG" else "JPEG") in of_kind["unchecked_about"]


def test_requests_without_the_token_are_refused(screen):
    for headers in ({}, {"X-NeedFix-Token": "wrong"}, {"X-NeedFix-Token": "ü"}):
        for path in GETS:
            assert screen.client.get(path, headers=headers).status_code == 403
        for path in POSTS:
            assert screen.client.post(path, json={}, headers=headers).status_code == 403
    assert screen.client.get(f"/api/view?token={TOKEN}").status_code == 403


def test_other_host_names_are_refused(screen):
    for host in ("evil.example", "evil.example:5000", "127.0.0.1.evil.example", "192.168.1.5"):
        for path in ("/", "/static/page.js", "/api/view"):
            answer = screen.client.get(path, headers=KEY, base_url=f"http://{host}")
            assert answer.status_code == 403
    assert screen.client.get("/", base_url="http://localhost:5000").status_code == 200


def test_posts_need_json(screen):
    base = "http://127.0.0.1:5000"
    for path in POSTS:
        form = screen.client.post(path, data={"version": 1}, headers=KEY, base_url=base)
        assert form.status_code == 415
        broken = screen.client.post(
            path, data="{", headers=KEY, base_url=base, content_type="application/json"
        )
        assert broken.status_code == 400


def test_a_whole_repair(screen):
    start = screen.get("/api/start").get_json()
    assert start["name"] == "a.bin" and start["length"] == len(screen.data)
    assert start["texts"]["save"] and start["kind"] == "PNG"
    view = screen.view()
    assert view["phase"] == "stuck" and not view["can_guess"]
    for offset, length in screen.junk:
        if view["phase"] == "solved":
            break
        answer = screen.post("/api/cut", version=view["version"], offset=offset, length=length)
        assert answer.status_code == 200 and answer.get_json()["version"] > view["version"]
        view = screen.view()
    assert view["phase"] == "solved" and view["outcome"] == "verified"
    saved = screen.post("/api/save", force=False).get_json()
    assert saved["path"] == str(screen.output)
    assert screen.output.read_bytes() == png_of_kind("sixteen-bit")


def test_undo_and_put_back(screen):
    first = screen.view()
    offset, length = screen.junk[0]
    screen.post("/api/cut", version=first["version"], offset=offset, length=length)
    view = screen.view()
    screen.post("/api/put-back", version=view["version"], index=0)
    view = screen.view()
    assert view["cuts"] == [] and view["can_undo"]
    screen.post("/api/undo", version=view["version"])
    assert len(screen.view()["cuts"]) == 1


def test_stale_and_bad_requests(screen):
    view = screen.view()
    offset, length = screen.junk[0]
    assert screen.post("/api/cut", version=view["version"], offset=offset, length=length).is_json
    screen.view()
    stale = screen.post("/api/cut", version=view["version"], offset=offset, length=length)
    assert stale.status_code == 409 and stale.get_json()["reason"] == "stale"
    version = screen.view()["version"]
    for path, body in [
        ("/api/cut", {}),
        ("/api/cut", {"version": version, "offset": "5", "length": 2}),
        ("/api/cut", {"version": version, "offset": True, "length": 2}),
        ("/api/cut", {"version": version, "offset": 0, "length": 2}),
        ("/api/cut", {"version": version, "offset": 10**30, "length": 2}),
        ("/api/look", {"version": version, "row": 3}),
        ("/api/put-back", {"version": version, "index": 99}),
        ("/api/save", {"force": "yes"}),
        ("/api/save", []),
    ]:
        answer = screen.client.post(path, json=body, headers=KEY, base_url="http://127.0.0.1:5000")
        assert answer.status_code == 400 and "Traceback" not in answer.text
        assert answer.get_json()["error"]
    for path in ("/api/bytes?start=-1&count=5", "/api/bytes?start=0&count=5000", "/api/bytes"):
        assert screen.get(path).status_code == 400
    for path in ("/api/picture?offset=1", "/api/picture?rows=x", "/api/view?after=x"):
        assert screen.get(path).status_code == 400
    assert screen.get("/api/nothing").status_code == 404


def test_unexpected_errors_reveal_nothing(screen, monkeypatch):
    def fail(*args, **options):
        raise RuntimeError("secret detail")

    screen.view()
    monkeypatch.setattr(screen.session, "picture", fail)
    answer = screen.get("/api/picture")
    assert answer.status_code == 500 and "secret" not in answer.text and answer.is_json


def test_bytes_and_pictures(screen):
    screen.view()
    answer = screen.get("/api/bytes?start=8&count=25")
    assert answer.data == screen.data[8:33]
    assert screen.get(f"/api/bytes?start={len(screen.data) - 3}&count=100").data == screen.data[-3:]
    offset, length = screen.junk[0]
    for query in ("", f"?offset={offset}&length={length}&top=5&rows=20&width=50"):
        picture = screen.get("/api/picture" + query)
        assert picture.mimetype == "image/png" and picture.data.startswith(b"\x89PNG")


def test_existing_file_is_not_overwritten_silently(screen):
    screen.view()
    screen.output.write_bytes(b"mine")
    refused = screen.post("/api/save", force=False)
    assert refused.status_code == 409 and refused.get_json()["reason"] == "exists"
    assert screen.output.read_bytes() == b"mine"
    assert screen.post("/api/save", force=True).status_code == 200
    assert screen.output.read_bytes() != b"mine"


def test_security_headers(screen):
    for path in ("/", "/static/page.js", "/api/view", "/api/nothing"):
        headers = screen.get(path).headers
        policy = headers["Content-Security-Policy"]
        assert "default-src 'self'" in policy and "img-src blob:" in policy
        assert "frame-ancestors 'none'" in policy and "unsafe" not in policy
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["Cache-Control"] == "no-store"
        assert headers["Referrer-Policy"] == "no-referrer"
        assert "Access-Control-Allow-Origin" not in headers


def test_ui_without_flask_explains_the_installation(tmp_path, monkeypatch, capsys):
    source = tmp_path / "a.png"
    source.write_bytes(png())
    monkeypatch.setitem(sys.modules, "needfix.ui.app", None)
    monkeypatch.setitem(sys.modules, "flask", None)
    assert main(["ui", str(source)]) == 2
    assert 'pip install "flask' in capsys.readouterr().err


@pytest.mark.parametrize("content", [b"no picture", b"nothing known"])
def test_ui_refuses_other_files(tmp_path, content, capsys):
    source = tmp_path / "a.jpg"
    source.write_bytes(content)
    assert main(["ui", str(source), "--no-browser"]) == 3


def test_interrupt_stops_server_and_workers(tmp_path, capsys, monkeypatch):
    data, _ = damaged(photo(), (9000, 22000, 34000, 47000, 60000))
    source = tmp_path / "a.bin"
    source.write_bytes(data)
    before = set(multiprocessing.active_children())
    seen = []

    def use(address):
        """Do what a browser does, and press Ctrl+C in the end."""
        try:
            base, _, token = address.partition("#")
            request = urllib.request.Request(base + "api/view", headers={"X-NeedFix-Token": token})
            with urllib.request.urlopen(request, timeout=20) as answer:
                seen.append(json.load(answer))
            time.sleep(2)
        finally:
            _thread.interrupt_main()

    def open_browser(address):
        threading.Thread(target=use, args=(address,), daemon=True).start()
        return True

    monkeypatch.setattr("webbrowser.open", open_browser)
    assert main(["ui", str(source), "--jobs", "2", "--budget", "1"]) == 0
    assert seen and seen[0]["phase"] == "working"
    assert "http://127.0.0.1:" in capsys.readouterr().out
    assert set(multiprocessing.active_children()) <= before
    assert not source.with_name("a.fixed.png").exists()


def page_files():
    root = resources.files("needfix.ui")
    names = (
        "templates/page.html",
        "templates/start.html",
        "static/page.css",
        "static/page.js",
        "static/start.js",
        "static/talk.js",
    )
    return {name: root.joinpath(name).read_text("utf-8") for name in names}


def test_page_loads_nothing_from_elsewhere():
    for name, content in page_files().items():
        assert not re.findall(r"https?:|//[a-z]|@import|url\(", content), name


def test_every_text_is_defined_and_used():
    files = page_files()
    script, page = files["static/page.js"], files["templates/page.html"]
    used = set(re.findall(r"texts\.(\w+)", script + page))
    used |= set(re.findall(r"say\(\"(\w+)\"", script))
    strings = set(re.findall(r'"(\w+)"', script))
    texts = messages.UI_TEXTS
    assert used <= set(texts)
    owners = {"by_engine", "by_person", "by_checksum"}
    assert set(texts) <= used | strings | owners


def test_every_text_of_the_first_page_is_used():
    page = page_files()["templates/start.html"]
    assert set(re.findall(r"texts\.(\w+)", page)) == set(messages.START_TEXTS)


def test_texts_are_written_in_one_place():
    for name, content in page_files().items():
        letters = re.findall(r"[çğıöşüÇĞİÖŞÜâ]", content)
        assert not letters, name


def test_page_names_its_buttons(screen):
    page = screen.client.get("/", base_url="http://127.0.0.1:5000").text
    assert messages.UI_TEXTS["put_back"] in page and "{{" not in page
    for button in re.findall(r"<button[^>]*>([^<]*)</button>", page):
        assert button.strip() or 'id="save"' in page  # the script names this one
    assert page.count('aria-label=""') == 0


# Dropping files.

BASE = "http://127.0.0.1:5000"


def drop(screen, content, name="b", **headers):
    path = "/api/open?" + urllib.parse.urlencode({"name": name})
    return screen.client.post(path, data=content, headers=KEY | headers, base_url=BASE)


def page_of(screen):
    text = screen.client.get("/", base_url=BASE).text
    return re.search(r'data-file="(\d+)"', text)[1], 'type="file"' in text


def test_a_file_is_dropped_repaired_and_downloaded(screen):
    number, is_empty = page_of(screen)
    assert not is_empty and screen.get("/api/start").get_json()["download"] is None
    assert screen.post("/api/close").status_code == 200
    assert not screen.session._thread.is_alive()
    other, is_empty = page_of(screen)
    assert is_empty and other != number
    for path in GETS:
        answer = screen.get(path)
        assert answer.status_code == 409 and answer.get_json()["reason"] == "other"
    data, _ = damaged(png_of_kind("sixteen-bit"), (2000,))
    assert drop(screen, data, "C:\\ctf\\a/ü <b>.dat").status_code == 200
    start = screen.get("/api/start").get_json()
    assert start["name"] == "ü <b>.dat" and start["download"] == "ü <b>.dat.fixed.png"
    assert start["length"] == len(data) and not page_of(screen)[1]
    screen.view()
    result = screen.get("/api/result")
    assert result.data == png_of_kind("sixteen-bit")
    assert result.headers["X-NeedFix-Outcome"] == "verified"
    # Nobody knows where the file came from.
    assert screen.post("/api/save", force=True).status_code == 400
    assert not screen.output.exists()


def test_hidden_data_is_offered_after_saving(tmp_path):
    hidden = b"PK\x03\x04" + bytes(range(100))
    screen = Screen(png() + hidden, tmp_path)
    try:
        screen.view()
        assert screen.post("/api/save").status_code == 200
        extra = screen.get("/api/extra").get_json()
        assert "ZIP" in extra["text"] and extra["name"] == "a.extra.zip"
        assert screen.get("/api/extra/file").data == hidden
    finally:
        screen.desk.clear()


def test_the_visible_part_is_offered_if_the_result_does_not_open(screen, tmp_path):
    screen.view()
    assert screen.post("/api/save").get_json()["outcome"] == "partial"
    assert screen.get("/api/preview").get_json() == {"name": "a.preview.png"}
    with Image.open(io.BytesIO(screen.get("/api/preview/file").data)) as shown:
        assert shown.convert("RGBA").getpixel((0, 0))[3] == 255
    whole = Screen(png(), tmp_path)
    try:
        whole.view()
        assert whole.get("/api/preview").get_json() == {"name": None}
        assert whole.get("/api/preview/file").status_code == 404
    finally:
        whole.desk.clear()


def test_nothing_is_offered_if_nothing_is_hidden(screen):
    screen.view()
    assert screen.get("/api/extra").get_json() == {"text": None, "name": None}
    assert screen.get("/api/extra/file").status_code == 404


def test_a_page_with_another_file_cannot_change_this_one(screen):
    number, _ = page_of(screen)
    old = screen.desk.now[1].session
    assert drop(screen, screen.data).status_code == 200
    assert not old._thread.is_alive()
    stale = KEY | {"X-NeedFix-File": number}
    for path in GETS:
        assert screen.client.get(path, headers=stale, base_url=BASE).status_code == 409
    for path in POSTS:
        answer = screen.client.post(path, json={"version": 1}, headers=stale, base_url=BASE)
        assert answer.status_code == 409 and answer.get_json()["reason"] == "other"
    now = KEY | {"X-NeedFix-File": page_of(screen)[0]}
    assert screen.client.get("/api/view", headers=now, base_url=BASE).status_code == 200


def test_a_file_that_is_refused_changes_nothing(screen, monkeypatch):
    before = screen.desk.now
    refused = drop(screen, b"nothing known")
    assert refused.status_code == 400 and "tan" in refused.get_json()["error"]
    monkeypatch.setitem(screen.app.config, "MAX_CONTENT_LENGTH", 1000)
    large = drop(screen, screen.data)
    assert large.status_code == 413 and "50 MB" in large.get_json()["error"]
    assert screen.desk.now == before and screen.get("/api/view").status_code == 200
    path = "/api/open?name=a"
    assert screen.client.post(path, data=screen.data, base_url=BASE).status_code == 403
    assert screen.desk.now == before


def test_a_slow_drop_does_not_replace_a_newer_file(screen):
    """Another tab has opened a file while this one was still being sent."""
    number = screen.desk.now[0]
    screen.desk.put("newer", screen.data)
    before = screen.desk.now
    with pytest.raises(OtherFileError):
        screen.desk.put("older", screen.data, number)
    assert screen.desk.now == before
    screen.desk.put("newest", screen.data, before[0])
    assert screen.desk.now[1].name == "newest"


def test_other_requests_stay_small(screen):
    body = {"version": 1, "more": "x" * 5000}
    answer = screen.post("/api/undo", **body)
    assert answer.status_code == 413


def test_ui_without_a_file(monkeypatch, tmp_path, capsys):
    seen = []
    monkeypatch.setattr("needfix.ui.app.serve", lambda desk, open_browser: seen.append(desk))
    assert main(["ui", "--no-browser", "--budget", "1", "--jobs", "1"]) == 0
    [desk] = seen
    assert desk.now[1] is None
    for content, words in ((b"", "boş"), (b"nothing known", "PNG, JPEG, GIF")):
        with pytest.raises(NeedFixError, match=words):
            desk.put("a", content)
    for content, name in ((png(), "a.fixed.png"), (gif(), "a.fixed.gif"), (bmp(), "a.fixed.bmp")):
        desk.put("a.dat", content)
        assert desk.now[1].download == name and desk.now[1].save is None
    desk.clear()
    assert main(["ui", "-o", str(tmp_path / "x.png")]) == 2
    assert "-o" in capsys.readouterr().err


def test_two_saves_at_once_do_not_collide(screen):
    screen.view()
    answers = []

    def save():
        client = screen.app.test_client()
        address = "http://127.0.0.1:5000"
        answer = client.post("/api/save", json={}, headers=KEY, base_url=address)
        answers.append(answer.status_code)

    threads = [threading.Thread(target=save) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(answers) == [200, 409, 409, 409] and screen.output.exists()


def test_nothing_is_saved_when_no_picture_opens(tmp_path):
    screen = Screen(png()[:8] + bytes(200), tmp_path)
    try:
        screen.view()
        assert screen.post("/api/save", force=True).status_code == 400
        assert not screen.output.exists()
    finally:
        screen.session.close()
