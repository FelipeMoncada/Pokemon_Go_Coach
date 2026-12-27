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


def chat(message: str, api_key: str, model: str, provider: str = "gemini", base_url: str = "") -> str:
    global _agent, _agent_provider
    if not api_key:
        return _err("Falta la clave del proveedor de IA (Ajustes).")
    if provider not in PROVIDERS:
        return _err(f"Proveedor desconocido: {provider}")
    key = f"{provider}|{base_url}"
    try:
        if _agent is None or _agent_provider != key:
            _agent = make_agent(provider, _tb(), model or None, api_key, base_url or None)
            _agent_provider = key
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


def models(api_key: str, provider: str = "gemini", base_url: str = "") -> str:
    try:
        return _ok(list_models(api_key, provider, base_url or None))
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


def run_tool(name: str, args_json: str) -> str:
    """Ejecuta una herramienta con argumentos estructurados (asistente con botones) y devuelve el texto."""
    import json as _json

    from .commands import render
    t0 = time.time()
    try:
        args = _json.loads(args_json or "{}")
    except ValueError:
        return _err("Argumentos inválidos.")
    result = _tb().call(name, args)
    out = render(name, result)
    return _ok({"reply": out, "seconds": round(time.time() - t0, 2), "teams": _result_teams(name, args, result)})


def _ids(team) -> list[str]:
    out = []
    for x in team or []:
        if isinstance(x, dict):
            x = x.get("name")
        sp = _tb().gm.find_species(str(x)) if x else None
        out.append(sp.species_id if sp else str(x))
    return out


def _moves_of_sets(sets) -> dict:
    return {x["speciesId"]: {"fast": x["fastMove"], "charged": list(x["chargedMoves"])} for x in sets or []}


def _result_teams(name: str, args: dict, r: dict) -> list[dict]:
    """Equipos que aparecen en un resultado, con los ataques EXACTOS de cada miembro, para los botones de
    seguimiento de la app (guardar, analizar, editar...): así cada equipo conserva sus propios ataques."""
    if "error" in r:
        return []
    fmt = args.get("format") or "gbl-great"
    teams: list[dict] = []

    def team(label, members, fmt_, moves):
        teams.append({"label": label, "members": members, "format": fmt_,
                      "moves": {k: v for k, v in moves.items() if k in members}})

    if name == "build_team" and r.get("mode") == "pool":
        name = "practice_teams"
    if name == "build_team":
        for i, t in enumerate(r.get("teams", []), 1):
            team(f"Equipo {i}", [m["speciesId"] for m in t["members"]], r["format"], _moves_of_sets(t["members"]))
    elif name == "practice_teams":
        mv = _moves_of_sets(r.get("sets"))
        for i, t in enumerate(r.get("practiceTeams", []), 1):
            team(f"Equipo {i}", [m["speciesId"] for m in t["members"]], r["format"], mv)
    elif name == "analyze_team":
        mv = {p["pokemon"]["speciesId"]: {"fast": p["pokemon"]["fastMove"], "charged": p["pokemon"]["chargedMoves"]}
              for p in r.get("members", [])}
        team("Este equipo", list(mv), fmt, mv)
    elif name in ("team_report", "suggest_team_members"):
        mv = _moves_of_sets(r.get("sets")) if r.get("sets") else {}
        team("Este equipo", _ids(args.get("team")), fmt, mv)
    elif name == "improve_team":
        cur = _ids(args.get("team"))
        mv = _moves_of_sets(r.get("sets"))
        team("Equipo actual", cur, fmt, mv)
        sw = r.get("recommendedSwap")
        if sw:
            new_mv = dict(mv)
            for m in r.get("members", []):
                if m["member"] == sw["out"]:
                    for x in m["replacements"]:
                        if x["speciesId"] == sw["in"]:
                            new_mv[sw["in"]] = {"fast": x["fastMove"], "charged": x["chargedMoves"]}
            team("Con el cambio", [sw["in"] if m == sw["out"] else m for m in cur], fmt, new_mv)
    elif name == "team_preview":
        mv = {}
        for x in args.get("my_team") or []:
            if isinstance(x, dict) and x.get("fast_move"):
                sp = _tb().gm.find_species(x["name"])
                if sp:
                    mv[sp.species_id] = {"fast": x["fast_move"], "charged": list(x.get("charged_moves") or [])}
        team("Trío recomendado", r["recommendedMaximin"]["trio"], "gbl-great", mv)
    return teams


def moves(species_id: str, format_key: str = "gbl-great") -> str:
    """Ataques que puede aprender un Pokémon y el set por defecto (PvPoke) en el formato."""
    from .analysis import get_meta, resolve_format
    tb = _tb()
    sp = tb.gm.find_species(species_id)
    if sp is None:
        return _err(f"No encontré {species_id}")
    try:
        fmt = resolve_format(tb.gm, format_key)
        b = get_meta(tb.gm, fmt).build_for(sp)
    except (ValueError, data.DataError) as exc:
        return _err(str(exc))

    def info(mid: str) -> dict:
        m = tb.gm.moves[mid]
        d = {"id": mid, "name": m.name, "type": m.type, "elite": mid in sp.elite_moves}
        if m.is_fast:
            d["detail"] = f"{m.power:g} daño · {m.energy_gain} energía · {m.turns} turno(s)"
        else:
            d["detail"] = f"{m.power:g} daño · {m.energy} energía"
        return d

    return _ok({"speciesId": sp.species_id, "name": sp.name,
                "fast": [info(m) for m in sp.fast_moves if m in tb.gm.moves],
                "charged": [info(m) for m in sp.charged_moves if m in tb.gm.moves],
                "default": {"fast": b.fast.move_id, "charged": [m.move_id for m in b.charged]}})


def species(format_key: str = "gbl-great") -> str:
    """Pokémon legales del formato en orden de ranking de PvPoke (para el selector con sugerencias)."""
    from .analysis import get_meta, resolve_format
    tb = _tb()
    try:
        fmt = resolve_format(tb.gm, format_key)
        rows = get_meta(tb.gm, fmt).rows
    except (ValueError, data.DataError) as exc:
        return _err(str(exc))
    out = []
    for i, r in enumerate(rows):
        sp = tb.gm.species.get(r["speciesId"])
        if sp is None or (fmt.cup != fmt.rankings_cup and not tb.gm.cup_allows(sp, fmt.cup, fmt.cp)[0]):
            continue
        out.append([sp.species_id, sp.name, i + 1, "/".join(sp.real_types), sp.dex])
    return _ok(out)


def formats() -> str:
    return _ok(_tb().list_formats()["formats"])
