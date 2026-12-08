"""Empaqueta la web app estática en dist/webapp (lista para cualquier hosting HTTPS).

Uso: python scripts/build_webapp.py [--out DIR]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "webapp"
PKG = ROOT / "pogo_coach"
# Módulos que se ejecutan en el navegador (sin CLI, FastAPI ni archivos estáticos de escritorio)
MODULES = ["__init__", "config", "net", "data", "gamemaster", "battle", "analysis", "tools", "agent",
           "commands", "browser"]


def build_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for m in MODULES:
            src = PKG / f"{m}.py"
            info = zipfile.ZipInfo(f"pogo_coach/{m}.py", date_time=(2020, 1, 1, 0, 0, 0))  # determinista
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, src.read_bytes())
    return buf.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "dist" / "webapp"))
    out = Path(ap.parse_args().out)
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(SRC, out)
    zbytes = build_zip()
    (out / "pogo_coach.zip").write_bytes(zbytes)
    h = hashlib.sha256(zbytes)
    for f in sorted(SRC.rglob("*")):
        if f.is_file():
            h.update(f.read_bytes())
    build = h.hexdigest()[:12]
    sw = out / "sw.js"
    sw.write_text(sw.read_text(encoding="utf-8").replace("__BUILD__", build), encoding="utf-8")
    (out / ".nojekyll").write_text("")
    print(f"Web app en {out} (build {build})")


if __name__ == "__main__":
    main()
