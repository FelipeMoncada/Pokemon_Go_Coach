"""El zip de la web app debe contener todo lo que importa pogo_coach.browser (fallo real detectado en e2e)."""
import importlib.util
import io
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_build():
    spec = importlib.util.spec_from_file_location("build_webapp", ROOT / "scripts" / "build_webapp.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_zip_is_self_contained(tmp_path):
    zbytes = _load_build().build_zip()
    with zipfile.ZipFile(io.BytesIO(zbytes)) as z:
        names = set(z.namelist())
        z.extractall(tmp_path)
    assert "pogo_coach/browser.py" in names and "pogo_coach/nlu.py" in names
    assert "pogo_coach/web.py" not in names and "pogo_coach/cli.py" not in names
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import pogo_coach.browser, pogo_coach.nlu, pogo_coach.commands; "
            "assert pogo_coach.browser.__file__.startswith(sys.argv[1])")
    r = subprocess.run([sys.executable, "-I", "-c", code, str(tmp_path)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
