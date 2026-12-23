import pkgutil
import subprocess
import sys

import needfix

_ALONE = """
import importlib, sys
for name in sys.argv[1:]:
    for loaded in [n for n in sys.modules if n.split(".")[0] == "needfix"]:
        del sys.modules[loaded]
    importlib.import_module(name)
"""


def test_every_module_can_be_imported_first():
    modules = pkgutil.walk_packages(needfix.__path__, "needfix.")
    names = [module.name for module in modules if not module.name.endswith("__main__")]
    assert "needfix.files" in names
    done = subprocess.run([sys.executable, "-c", _ALONE, *names], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
