"""Descarga y caché local de los datos publicados por PvPoke.

Los archivos se guardan en ``data/cache`` replicando la ruta de ``src/data`` del
repositorio de PvPoke. Un archivo ``meta.json`` registra cuándo se descargó cada
uno y, si fue posible, el commit de PvPoke del que proviene (trazabilidad).
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config, net

RANKING_CATEGORIES = ("overall", "leads", "closers", "switches", "chargers", "attackers", "consistency")
_TIMEOUT = 60


class DataError(RuntimeError):
    pass


def _cache_path(rel: str) -> Path:
    return config.CACHE_DIR / rel


def _meta_path() -> Path:
    return config.CACHE_DIR / "meta.json"


def read_meta() -> dict[str, Any]:
    p = _meta_path()
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"files": {}}


def _write_meta(meta: dict[str, Any]) -> None:
    _meta_path().parent.mkdir(parents=True, exist_ok=True)
    _meta_path().write_text(json.dumps(meta, indent=1, ensure_ascii=False), encoding="utf-8")


def _is_fresh(rel: str) -> bool:
    p = _cache_path(rel)
    if not p.exists():
        return False
    age_h = (time.time() - p.stat().st_mtime) / 3600
    return age_h < config.CACHE_TTL_HOURS


def latest_pvpoke_commit() -> dict[str, str] | None:
    """Commit más reciente de PvPoke (API pública de GitHub; puede fallar por límite de tasa)."""
    try:
        r = net.get(config.PVPOKE_COMMITS_API, timeout=_TIMEOUT,
                    headers={"Accept": "application/vnd.github+json"})
        if r.status_code != 200:
            return None
        j = r.json()
        return {"sha": j["sha"], "date": j["commit"]["committer"]["date"]}
    except (net.NetError, KeyError, ValueError):
        return None


def fetch(rel: str, force: bool = False, allow_stale: bool = True) -> Any:
    """Devuelve el JSON de ``src/data/<rel>``, descargándolo si no está en caché o está obsoleto.

    Si la descarga falla y existe una copia antigua, se usa la copia antigua
    (``allow_stale``) y queda registrado en ``meta.json``.
    """
    p = _cache_path(rel)
    if not force and _is_fresh(rel):
        return json.loads(p.read_text(encoding="utf-8"))
    url = f"{config.PVPOKE_RAW}/{rel}"
    try:
        r = net.get(url, timeout=_TIMEOUT)
        if r.status_code == 404:
            raise DataError(f"PvPoke no publica {rel} (404).")
        if r.status_code != 200:
            raise net.NetError(f"HTTP {r.status_code}")
        payload = r.json()
    except (net.NetError, ValueError) as exc:
        if allow_stale and p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
        raise DataError(f"No se pudo descargar {url}: {exc}") from exc
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    meta = read_meta()
    meta["files"][rel] = {"downloaded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _write_meta(meta)
    return payload


def gamemaster(force: bool = False) -> dict[str, Any]:
    return fetch("gamemaster.json", force=force)


def rankings(cup: str, cp: int, category: str = "overall", force: bool = False) -> list[dict[str, Any]]:
    if category not in RANKING_CATEGORIES:
        raise DataError(f"Categoría desconocida: {category}. Opciones: {', '.join(RANKING_CATEGORIES)}")
    return fetch(f"rankings/{cup}/{category}/rankings-{cp}.json", force=force)


def update_all(extra: list[tuple[str, int]] | None = None, include_featured: bool = True) -> dict[str, Any]:
    """Fuerza la descarga del gamemaster y de los rankings 'overall' de las ligas abiertas, de
    los formatos destacados por PvPoke (si ``include_featured``) y de las copas ``extra``."""
    gm = gamemaster(force=True)
    cups = [("all", 1500), ("all", 2500), ("all", 10000)]
    for f in gm.get("formats", []) if include_featured else []:
        if f.get("cup") not in ("custom",) and not f.get("hideRankings"):
            cups.append((f["cup"], int(f["cp"])))
    cups += list(extra or [])
    done, failed = [], []
    for cup, cp in dict.fromkeys(cups):
        try:
            rankings(cup, cp, force=True)
            done.append(f"{cup}/{cp}")
        except DataError as exc:
            failed.append(f"{cup}/{cp}: {exc}")
    meta = read_meta()
    meta["gamemaster_timestamp"] = gm.get("timestamp")
    commit = latest_pvpoke_commit()
    if commit:
        meta["pvpoke_commit"] = commit
    meta["last_update_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _write_meta(meta)
    return {"gamemaster_timestamp": gm.get("timestamp"), "pvpoke_commit": commit,
            "rankings_updated": done, "failed": failed}
