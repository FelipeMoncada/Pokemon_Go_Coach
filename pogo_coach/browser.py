"""Punto de entrada para la web app (Pyodide en un Web Worker).

Todas las funciones devuelven una cadena JSON para cruzar la frontera Python/JS sin
conversiones de proxies. La clave de Gemini llega en cada llamada desde el
almacenamiento local del navegador; aquí no se guarda en disco.
"""
from __future__ import annotations

import json
import time
from typing import Any

from . import config, data
from .agent import PROVIDERS, LLMError, list_models, make_agent
from .commands import run_command
from .tools import Toolbox

_toolbox: Toolbox | None = None
_agent = None
_agent_provider: str | None = None


def _ok(result: Any) -> str:
    return json.dumps({"ok": True, "result": result}, ensure_ascii=False)


def _err(msg: str) -> str:
    return json.dumps({"ok": False, "error": msg}, ensure_ascii=False)


def _tb() -> Toolbox:
    global _toolbox
    if _toolbox is None:
        _toolbox = Toolbox()
    return _toolbox


def init() -> str:
    """Carga (o descarga, si la caché no existe o está obsoleta) el gamemaster y el ranking principal."""
    t0 = time.time()
    try:
        gm = _tb().gm
        data.rankings("all", 1500)
    except data.DataError as exc:
        return _err(f"No se pudieron obtener los datos de PvPoke: {exc}")
    return _ok({"gamemaster": gm.timestamp, "seconds": round(time.time() - t0, 2)})


def status() -> str:
    return _ok(_tb().data_status())


def command(line: str) -> str:
    t0 = time.time()
    out = run_command(_tb(), line)
    return _ok({"reply": out, "seconds": round(time.time() - t0, 2)})


def chat(message: str, api_key: str, model: str, provider: str = "gemini") -> str:
    global _agent, _agent_provider
    if not api_key:
        return _err("Falta la clave del proveedor de IA (Ajustes).")
    try:
        if _agent is None or _agent_provider != provider:
            _agent = make_agent(provider, _tb(), model or None, api_key)
            _agent_provider = provider
    except LLMError as exc:
        return _err(str(exc))
    _agent.api_key = api_key
    _agent.model = model or PROVIDERS[provider]["default_model"]
    t0 = time.time()
    try:
        turn = _agent.ask(message)
    except LLMError as exc:
        return _err(str(exc))
    return _ok({"reply": turn.reply, "toolCalls": turn.tool_calls, "seconds": round(time.time() - t0, 2)})


def reset() -> str:
    if _agent is not None:
        _agent.reset()
    return _ok(True)


def models(api_key: str, provider: str = "gemini") -> str:
    try:
        return _ok(list_models(api_key, provider))
    except LLMError as exc:
        return _err(str(exc))


def update() -> str:
    """Fuerza la descarga del gamemaster y de los rankings de los formatos base."""
    global _toolbox
    from .analysis import BASE_FORMATS, get_meta
    from .battle import rating
    try:
        # En el teléfono solo los formatos base (las demás copas se bajan al usarlas)
        res = data.update_all([(f.rankings_cup, f.cp) for f in BASE_FORMATS.values()], include_featured=False)
    except data.DataError as exc:
        return _err(str(exc))
    get_meta.cache_clear()
    rating.cache_clear()  # los Build se comparan por ids: tras un rebalanceo el caché quedaría obsoleto
    _toolbox = None  # recargar el gamemaster nuevo
    if _agent is not None:
        _agent.toolbox = _tb()
    return _ok(res)
