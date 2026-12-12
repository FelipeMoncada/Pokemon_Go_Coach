"""Herramientas deterministas expuestas al modelo de lenguaje (function calling) y a la CLI.

Cada herramienta recibe argumentos JSON simples y devuelve un dict serializable. El
modelo NO calcula nada por sí mismo: todos los números salen de aquí.
"""
from __future__ import annotations

import traceback
from typing import Any, Callable

from . import data
from .analysis import (Format, analyze_team, counters, get_meta, list_formats, resolve_format,
                       suggest_additions, team_preview_pick)
from .battle import SCENARIOS, Build, simulate
from .gamemaster import TYPES, GameMaster, effectiveness

ROLE_NAMES = ["leads", "closers", "switches", "chargers", "attackers", "consistency"]


class ToolError(ValueError):
    pass


class Toolbox:
    def __init__(self, gm: GameMaster | None = None):
        self._gm = gm
        self.notes: list[str] = []  # interpretaciones hechas durante la última llamada

    @property
    def gm(self) -> GameMaster:
        if self._gm is None:
            self._gm = GameMaster()
        return self._gm

    # --- utilidades -------------------------------------------------------------
    def _fmt(self, key: str | None) -> Format:
        return resolve_format(self.gm, key or "gbl-great")

    def _species(self, name: str, fmt: Format | None = None):
        sp = self.gm.find_species(name)
        if sp is None:
            forms = self.gm.forms_of(name)
            if forms:
                # Nombre base con varias formas: se elige la mejor rankeada en el formato y se avisa
                order = {}
                if fmt is not None:
                    try:
                        order = {r["speciesId"]: i for i, r in enumerate(get_meta(self.gm, fmt).rows)}
                    except data.DataError:
                        order = {}
                forms.sort(key=lambda f: order.get(f.species_id, 10**6))
                chosen = forms[0]
                self.notes.append(f"'{name}' tiene varias formas ({', '.join(f.species_id for f in forms)}); "
                                  f"usé {chosen.species_id}.")
                return chosen
            sug = self.gm.suggest_species(name)
            raise ToolError(f"No encontré '{name}'. ¿Quizás: {', '.join(sug) or 'sin sugerencias'}? "
                            "Use el nombre en inglés o el speciesId (p. ej. 'stunfisk_galarian').")
        return sp

    def _build(self, fmt: Format, spec: dict[str, Any] | str) -> Build:
        if isinstance(spec, str):
            spec = {"name": spec}
        sp = self._species(spec["name"], fmt)
        fast = spec.get("fast_move")
        charged = spec.get("charged_moves")
        if fast:
            m = self.gm.find_move(fast)
            if m is None:
                raise ToolError(f"Ataque rápido desconocido: {fast}")
            fast = m.move_id
            if fast not in sp.fast_moves:
                raise ToolError(f"{sp.name} no puede aprender {m.name}. Rápidos: {sp.fast_moves}")
        if charged:
            ids = []
            for c in charged:
                m = self.gm.find_move(c)
                if m is None:
                    raise ToolError(f"Ataque cargado desconocido: {c}")
                if m.move_id not in sp.charged_moves:
                    raise ToolError(f"{sp.name} no puede aprender {m.name}. Cargados: {sp.charged_moves}")
                ids.append(m.move_id)
            charged = ids
        ivs = tuple(spec["ivs"]) if spec.get("ivs") else None
        if ivs is not None and (len(ivs) != 3 or not all(0 <= int(x) <= 15 for x in ivs)):
            raise ToolError("ivs debe ser [ataque, defensa, ps] con valores 0-15")
        meta = get_meta(self.gm, fmt)
        return meta.build_for(sp, fast=fast, charged=charged, ivs=ivs, level=spec.get("level"))

    # --- herramientas -----------------------------------------------------------
    def data_status(self) -> dict[str, Any]:
        meta = data.read_meta()
        return {"gamemasterTimestamp": self.gm.timestamp, "lastUpdateUtc": meta.get("last_update_utc"),
                "pvpokeCommit": meta.get("pvpoke_commit"), "source": "github.com/pvpoke/pvpoke (MIT)",
                "cachedFiles": len(meta.get("files", {}))}

    def list_formats(self) -> dict[str, Any]:
        return {"formats": list_formats(self.gm)}

    def pokemon_info(self, name: str, format: str | None = None) -> dict[str, Any]:
        fmt = self._fmt(format)
        sp = self._species(name, fmt)
        meta = get_meta(self.gm, fmt)
        r = meta.by_id.get(sp.species_id)
        b = meta.build_for(sp)
        legal, why = self.gm.cup_allows(sp, fmt.cup, fmt.cp)
        out: dict[str, Any] = {
            "speciesId": sp.species_id, "name": sp.name, "dex": sp.dex, "types": sp.real_types,
            "baseStats": sp.base, "tags": sp.tags, "format": fmt.key, "legalInFormat": legal, "legalityNote": why,
            "defaultBuild": b.to_dict(),
            "fastMoves": [self.gm.moves[m].to_dict() | {"elite": m in sp.elite_moves} for m in sp.fast_moves if m in self.gm.moves],
            "chargedMoves": [self.gm.moves[m].to_dict() | {"elite": m in sp.elite_moves} for m in sp.charged_moves if m in self.gm.moves],
            "weaknesses": {t: round(effectiveness(t, sp.types), 3) for t in TYPES if round(effectiveness(t, sp.types), 3) > 1},
            "resistances": {t: round(effectiveness(t, sp.types), 3) for t in TYPES if round(effectiveness(t, sp.types), 3) < 1},
        }
        if r:
            rank = next(i for i, x in enumerate(meta.rows) if x["speciesId"] == sp.species_id) + 1
            out["pvpoke"] = {
                "rank": rank, "score": r.get("score"), "roleScores": dict(zip(ROLE_NAMES, r.get("scores", []))),
                "recommendedMoveset": r.get("moveset"), "topMatchups": r.get("matchups"), "topCounters": r.get("counters"),
                "editorScore": r.get("editorScore"), "editorNotes": r.get("editorNotes"),
            }
        else:
            out["pvpoke"] = None
        return out

    def move_info(self, name: str) -> dict[str, Any]:
        m = self.gm.find_move(name)
        if m is None:
            raise ToolError(f"Movimiento desconocido: {name}. Use el nombre en inglés.")
        d = m.to_dict()
        if m.is_fast:
            d["damagePerTurn"] = round(m.power / m.turns, 2)
            d["energyPerTurn"] = round(m.energy_gain / m.turns, 2)
        else:
            d["damagePerEnergy"] = round(m.power / max(m.energy, 1), 3)
        d["learnedBy"] = sorted(sp.species_id for sp in self.gm.species.values()
                                if m.move_id in sp.fast_moves or m.move_id in sp.charged_moves)[:60]
        return d

    def type_effectiveness(self, attack_type: str, defender_types: list[str]) -> dict[str, Any]:
        for t in [attack_type, *defender_types]:
            if t not in TYPES:
                raise ToolError(f"Tipo desconocido: {t}. Tipos válidos (inglés): {TYPES}")
        return {"multiplier": round(effectiveness(attack_type, defender_types), 4)}

    def top_rankings(self, format: str | None = None, category: str = "overall", n: int = 20,
                     type_filter: str | None = None) -> dict[str, Any]:
        fmt = self._fmt(format)
        meta = get_meta(self.gm, fmt, category)
        rows = []
        for i, r in enumerate(meta.rows):
            sp = self.gm.species.get(r["speciesId"])
            if sp is None:
                continue
            if fmt.cup != fmt.rankings_cup and not self.gm.cup_allows(sp, fmt.cup, fmt.cp)[0]:
                continue
            if type_filter and type_filter not in sp.types:
                continue
            rows.append({"rank": i + 1, "speciesId": sp.species_id, "name": sp.name, "types": sp.real_types,
                         "score": r.get("score"), "moveset": r.get("moveset")})
            if len(rows) >= min(int(n), 100):
                break
        return {"format": fmt.key, "category": category, "source": "PvPoke", "gamemaster": self.gm.timestamp,
                "note": "Puntuaciones de simulación de PvPoke (con ajuste editorial cuando existe editorScore); no son datos de uso real.",
                "rankings": rows}

    def simulate_battle(self, pokemon_a: dict | str, pokemon_b: dict | str, format: str | None = None,
                        shields_a: int | None = None, shields_b: int | None = None,
                        include_log: bool = False) -> dict[str, Any]:
        fmt = self._fmt(format)
        a, b = self._build(fmt, pokemon_a), self._build(fmt, pokemon_b)
        out: dict[str, Any] = {"a": a.to_dict(), "b": b.to_dict(), "format": fmt.key}
        if shields_a is not None or shields_b is not None:
            sa, sb = int(shields_a or 0), int(shields_b or 0)
            res = simulate(a, b, (sa, sb), with_log=include_log)
            out["results"] = {f"{sa}-{sb}": res.to_dict() if include_log else
                              {"ratings": list(res.ratings), "hpLeft": list(res.hp_left), "turns": res.turns}}
        else:
            out["results"] = {}
            for s, sh in SCENARIOS.items():
                res = simulate(a, b, sh, with_log=include_log)
                out["results"][s] = res.to_dict() if include_log else {"ratings": list(res.ratings),
                                                                       "hpLeft": list(res.hp_left), "turns": res.turns}
        out["note"] = "rating de A (0-1000); >500 gana A. Simulador propio aproximado (ver README)."
        return out

    def analyze_team(self, team: list[dict | str], format: str | None = None, meta_size: int = 50) -> dict[str, Any]:
        fmt = self._fmt(format)
        if not team:
            raise ToolError("El equipo está vacío.")
        members = [self._build(fmt, s) for s in team]
        return analyze_team(self.gm, fmt, members, n_meta=max(10, min(int(meta_size), 100)))

    def suggest_team_members(self, team: list[dict | str], format: str | None = None, top: int = 5) -> dict[str, Any]:
        fmt = self._fmt(format)
        members = [self._build(fmt, s) for s in team]
        if len(members) >= fmt.team_size:
            raise ToolError(f"El equipo ya tiene {len(members)} miembros (máximo {fmt.team_size}).")
        return suggest_additions(self.gm, fmt, members, top=max(1, min(int(top), 10)))

    def find_counters(self, target: dict | str, format: str | None = None, top: int = 10) -> dict[str, Any]:
        fmt = self._fmt(format)
        t = self._build(fmt, target)
        return {"target": t.to_dict(), "format": fmt.key, "counters": counters(self.gm, fmt, t, top=max(1, min(int(top), 20)))}

    def team_preview(self, my_team: list[dict | str], their_team: list[dict | str],
                     format: str | None = "pp-championship") -> dict[str, Any]:
        fmt = self._fmt(format)
        mine = [self._build(fmt, s) for s in my_team]
        theirs = [self._build(fmt, s) for s in their_team]
        if len(mine) < 3 or len(theirs) < 3:
            raise ToolError("Se necesitan al menos 3 Pokémon por lado.")
        return team_preview_pick(self.gm, mine, theirs)

    def build_team(self, seeds: list[dict | str], format: str | None = None, alternatives: int = 3) -> dict[str, Any]:
        from .teambuilder import build_team
        fmt = self._fmt(format)
        return build_team(self.gm, fmt, [self._build(fmt, s) for s in seeds], alternatives=max(1, min(int(alternatives), 10)))

    def improve_team(self, team: list[dict | str], format: str | None = None) -> dict[str, Any]:
        from .teambuilder import improve_team
        fmt = self._fmt(format)
        return improve_team(self.gm, fmt, [self._build(fmt, s) for s in team])

    def team_report(self, team: list[dict | str], format: str | None = None) -> dict[str, Any]:
        from .teambuilder import team_report
        fmt = self._fmt(format)
        if not team:
            raise ToolError("El equipo está vacío.")
        return team_report(self.gm, fmt, [self._build(fmt, s) for s in team])

    def practice_teams(self, pp_team: list[dict | str], gbl_format: str | None = "gbl-great", top: int = 5) -> dict[str, Any]:
        from .teambuilder import practice_from_pp
        pp = self._fmt("pp-championship")
        gbl = self._fmt(gbl_format or "gbl-great")
        if gbl.team_size != 3:
            raise ToolError("El formato de práctica debe ser de GBL (equipos de 3).")
        return practice_from_pp(self.gm, [self._build(pp, s) for s in pp_team], gbl, top=max(1, min(int(top), 20)))

    # --- registro ---------------------------------------------------------------
    def registry(self) -> dict[str, Callable[..., dict[str, Any]]]:
        return {name: getattr(self, name) for name in TOOL_SCHEMAS}

    def call(self, name: str, args: dict[str, Any] | None) -> dict[str, Any]:
        fn = self.registry().get(name)
        if fn is None:
            return {"error": f"Herramienta desconocida: {name}"}
        self.notes = []
        try:
            result = fn(**(args or {}))
            if self.notes:
                result["interpretations"] = list(self.notes)
            return result
        except (ToolError, ValueError, data.DataError) as exc:
            return {"error": str(exc)}
        except TypeError as exc:
            return {"error": f"Argumentos inválidos para {name}: {exc}"}
        except Exception as exc:  # noqa: BLE001 - se informa al modelo, no se oculta
            return {"error": f"Error interno en {name}: {exc}", "trace": traceback.format_exc(limit=3)}


# --- Esquemas para Gemini (subconjunto OpenAPI) ---------------------------------
_POKEMON_SPEC = {
    "type": "object",
    "description": "Pokémon. 'name' en inglés o speciesId (p. ej. 'Medicham', 'stunfisk_galarian', 'Swampert (Shadow)'). "
                   "Movimientos e IVs opcionales; si faltan se usa el set e IVs por defecto de PvPoke.",
    "properties": {
        "name": {"type": "string"},
        "fast_move": {"type": "string", "description": "id o nombre en inglés del ataque rápido"},
        "charged_moves": {"type": "array", "items": {"type": "string"}, "description": "1 o 2 ataques cargados"},
        "ivs": {"type": "array", "items": {"type": "integer"}, "description": "[ataque, defensa, ps], 0-15"},
        "level": {"type": "number"},
    },
    "required": ["name"],
}
_FORMAT = {"type": "string", "description": "Clave de formato: gbl-great, gbl-ultra, gbl-master, pp-championship, "
                                            "pp-laic2027 o 'copa:pc' (ver list_formats). Por defecto gbl-great."}

TOOL_SCHEMAS: dict[str, dict[str, Any]] = {
    "data_status": {"description": "Fecha y origen de los datos (gamemaster y rankings de PvPoke).",
                    "parameters": {"type": "object", "properties": {}}},
    "list_formats": {"description": "Lista los formatos/copas disponibles (GBL, Play! Pokémon y copas especiales).",
                     "parameters": {"type": "object", "properties": {}}},
    "pokemon_info": {"description": "Ficha de un Pokémon: tipos, estadísticas, ataques, debilidades, legalidad y ranking de PvPoke en el formato.",
                     "parameters": {"type": "object", "properties": {"name": {"type": "string"}, "format": _FORMAT},
                                    "required": ["name"]}},
    "move_info": {"description": "Datos PvP de un ataque (poder, energía, turnos, efectos).",
                  "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    "type_effectiveness": {"description": "Multiplicador de efectividad de un tipo atacante contra tipos defensores (nombres en inglés).",
                           "parameters": {"type": "object", "properties": {
                               "attack_type": {"type": "string"},
                               "defender_types": {"type": "array", "items": {"type": "string"}}},
                               "required": ["attack_type", "defender_types"]}},
    "top_rankings": {"description": "Top del ranking de PvPoke de un formato y rol (overall, leads, closers, switches, chargers, attackers, consistency).",
                     "parameters": {"type": "object", "properties": {
                         "format": _FORMAT, "category": {"type": "string"}, "n": {"type": "integer"},
                         "type_filter": {"type": "string", "description": "filtrar por tipo (inglés)"}}}},
    "simulate_battle": {"description": "Simula un combate 1v1 (escenarios 0-0, 1-1, 2-2 de escudos, o uno concreto).",
                        "parameters": {"type": "object", "properties": {
                            "pokemon_a": _POKEMON_SPEC, "pokemon_b": _POKEMON_SPEC, "format": _FORMAT,
                            "shields_a": {"type": "integer"}, "shields_b": {"type": "integer"},
                            "include_log": {"type": "boolean"}}, "required": ["pokemon_a", "pokemon_b"]}},
    "analyze_team": {"description": "Analiza un equipo (3 en GBL, hasta 6 en Play! Pokémon) contra el meta: cobertura, amenazas, perfil de tipos, legalidad y, con 6, mejores tríos.",
                     "parameters": {"type": "object", "properties": {
                         "team": {"type": "array", "items": _POKEMON_SPEC}, "format": _FORMAT,
                         "meta_size": {"type": "integer", "description": "tamaño del meta (10-100, por defecto 50)"}},
                         "required": ["team"]}},
    "suggest_team_members": {"description": "Sugiere el siguiente miembro para completar un equipo, evaluando candidatos del ranking contra el meta.",
                             "parameters": {"type": "object", "properties": {
                                 "team": {"type": "array", "items": _POKEMON_SPEC}, "format": _FORMAT,
                                 "top": {"type": "integer"}}, "required": ["team"]}},
    "find_counters": {"description": "Mejores counters del meta contra un Pokémon objetivo.",
                      "parameters": {"type": "object", "properties": {
                          "target": _POKEMON_SPEC, "format": _FORMAT, "top": {"type": "integer"}}, "required": ["target"]}},
    "build_team": {"description": "Construye equipos completos (3 en GBL, 6 en Play! Pokémon) a partir de 1 o más Pokémon base, "
                                  "con candidatos y pesos del ranking de PvPoke y roles lead/switch/closer en GBL.",
                   "parameters": {"type": "object", "properties": {
                       "seeds": {"type": "array", "items": _POKEMON_SPEC}, "format": _FORMAT,
                       "alternatives": {"type": "integer", "description": "cuántas alternativas (1-10)"}},
                       "required": ["seeds"]}},
    "improve_team": {"description": "Indica qué miembro aporta menos al equipo y por cuál conviene sustituirlo (con el cambio en cobertura).",
                     "parameters": {"type": "object", "properties": {
                         "team": {"type": "array", "items": _POKEMON_SPEC}, "format": _FORMAT}, "required": ["team"]}},
    "team_report": {"description": "Fortalezas y debilidades de un equipo, cada una con su dato: amenazas sin respuesta, "
                                   "dependencias de un solo miembro, tipos, sensibilidad a escudos y roles.",
                    "parameters": {"type": "object", "properties": {
                        "team": {"type": "array", "items": _POKEMON_SPEC}, "format": _FORMAT}, "required": ["team"]}},
    "practice_teams": {"description": "A partir de un equipo de Play! Pokémon (hasta 6), los mejores tríos para practicar en GBL, con roles.",
                       "parameters": {"type": "object", "properties": {
                           "pp_team": {"type": "array", "items": _POKEMON_SPEC},
                           "gbl_format": {"type": "string", "description": "por defecto gbl-great"},
                           "top": {"type": "integer", "description": "cuántos tríos (1-20; con 6 Pokémon hay 20 en total)"}},
                       "required": ["pp_team"]}},
    "team_preview": {"description": "Play! Pokémon: dado mi equipo de 6 y el del rival (listas abiertas), recomienda qué 3 llevar.",
                     "parameters": {"type": "object", "properties": {
                         "my_team": {"type": "array", "items": _POKEMON_SPEC},
                         "their_team": {"type": "array", "items": _POKEMON_SPEC}, "format": _FORMAT},
                         "required": ["my_team", "their_team"]}},
}


def gemini_function_declarations() -> list[dict[str, Any]]:
    return [{"name": n, **s} for n, s in TOOL_SCHEMAS.items()]
