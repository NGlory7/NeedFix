"""Install the package like a user would, and try it far away from its source.

    python tools/try_install.py

The other tests import the package from its source folder. Only this one notices if a file is
missing in what gets installed. It makes a new environment in a temporary folder, so it needs
the network, and ends with an error as soon as something is wrong.
"""

import os
import re
import signal
import subprocess
import tempfile
import urllib.error
import urllib.request
import venv
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1]
STATIC = SOURCE / "src" / "needfix" / "ui" / "static"
WINDOWS = os.name == "nt"
PATIENCE = 120
MAKE = """
import random
from PIL import Image
noise = random.Random(1).randbytes(200 * 150 * 3)
Image.frombytes("RGB", (200, 150), noise).save("a.png")
"""


class Environment:
    def __init__(self, folder: Path) -> None:
        self.work = folder / "work"
        self.work.mkdir()
        venv.create(folder / "venv", with_pip=True)
        self.python = folder / "venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
        # Nothing of the environment that runs this may be found.
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "PIP_"))}
        self.variables = {**kept, "PYTHONUTF8": "1"}
        self.plain = {**kept, "PYTHONIOENCODING": "cp1252"}
        """A console that does not know all Turkish letters."""

    def run(self, *command: str, code: int = 0) -> str:
        done = subprocess.run(
            [str(self.python), *command],
            cwd=self.work,
            env=self.variables,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=5 * PATIENCE,
        )
        shown = (done.stdout + done.stderr).strip()
        if done.returncode != code:
            raise SystemExit(f"{command} ended with {done.returncode}, not {code}:\n{shown}")
        return shown

    def install(self, what: str) -> None:
        self.run("-m", "pip", "install", "--quiet", "--disable-pip-version-check", what)

    def needfix(self, *command: str, code: int = 0) -> str:
        return self.run("-m", "needfix", *command, code=code)


def check(right: bool, what: str) -> None:
    # Not every console knows the Turkish letters.
    shown = what.encode("ascii", "backslashreplace").decode()
    print("ok  " if right else "BAD ", shown, flush=True)
    if not right:
        raise SystemExit(1)


def try_repair(place: Environment) -> None:
    place.run("-c", MAKE)
    place.needfix("corrupt", "a.png", "--seed", "1", "--count", "2", "--header")
    check("PNG" in place.needfix("identify", "a.corrupt"), "identify")
    place.needfix("scan", "a.corrupt", code=1)
    place.needfix("repair", "a.corrupt")
    original, repaired = (place.work / name for name in ("a.png", "a.fixed.png"))
    check(original.read_bytes() == repaired.read_bytes(), "the repaired file is the original one")


def try_screen(place: Environment, *file: str) -> None:
    command = [str(place.python), "-u", "-m", "needfix", "ui", "--no-browser", *file]
    options = {} if WINDOWS else {"start_new_session": True}
    server = subprocess.Popen(
        command,
        cwd=place.work,
        env=place.variables,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        **options,
    )
    try:
        assert server.stdout
        line = server.stdout.readline()
        found = re.search(r"(http://[\d.:]+)/#(\S+)", line)
        check(found is not None, f"the screen starts: {line.split('#')[0].strip()}")
        assert found
        address, token = found.groups()

        def get(path: str) -> bytes:
            asked = urllib.request.Request(address + path, headers={"X-NeedFix-Token": token})
            try:
                with urllib.request.urlopen(asked, timeout=PATIENCE) as answer:
                    return bytes(answer.read())
            except urllib.error.HTTPError as error:
                raise SystemExit(f"BAD  {path}: {error}") from None

        check(b"<script" in get("/"), "the page")
        for path in sorted(STATIC.iterdir()):
            check(get(f"/static/{path.name}") == path.read_bytes(), path.name)
        if file:
            check(b'"PNG"' in get("/api/start"), "the file is on the screen")
    finally:
        if WINDOWS:
            kill = ["taskkill", "/T", "/F", "/PID", str(server.pid)]
            subprocess.run(kill, capture_output=True, check=False)
        else:
            os.killpg(server.pid, signal.SIGKILL)
        server.wait()


def main() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        place = Environment(Path(folder))
        place.install(str(SOURCE))
        version = place.needfix("--version").strip()
        where = place.run("-c", "import needfix; print(needfix.__file__)").strip()
        check(str(SOURCE) not in where, f"{version} is installed, not used from its source")
        try_repair(place)
        place.variables, usual = place.plain, place.variables
        check("PNG" in place.needfix("identify", "a.corrupt"), "a console without Turkish letters")
        place.variables = usual
        check("Flask" in place.needfix("ui", "a.corrupt", code=2), "no screen without Flask")
        place.install(f"{SOURCE}[ui]")
        try_screen(place, "a.corrupt")
        try_screen(place)
    print("The installed package works.")


if __name__ == "__main__":
    main()
