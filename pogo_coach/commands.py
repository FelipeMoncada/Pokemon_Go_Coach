"""Modo de comandos sin IA (y formateo legible de resultados de herramientas).

Sintaxis de un Pokémon: ``Nombre`` o ``Nombre:RAPIDO/CARGADO1/CARGADO2`` (ids o nombres en inglés).
Equipos: Pokémon separados por comas.
"""
from __future__ import annotations

import json
import shlex
from typing import Any

from .tools import Toolbox

HELP = """Comandos exactos (opcionales: también puedes escribir preguntas normales, p. ej. «analiza mi equipo: Medicham, Azumarill, Registeel»):
  /formatos                               formatos disponibles
  /estado                                 fecha y origen de los datos
  /top [formato] [n] [rol]                ranking PvPoke (rol: overall, leads, closers, switches, chargers, attackers, consistency)
  /info <pokemon> [formato]               ficha del Pokémon
  /ataque <ataque>                        datos de un ataque
  /sim <A> vs <B> [formato]               combate 1v1 (0-0, 1-1, 2-2 escudos)
  /equipo <formato> <A, B, C[, ...]>      análisis de equipo
  /armar <formato> <A, B>                 equipos completos desde 1 o más Pokémon base (también /sugerir)
  /counters <formato> <pokemon>           counters del meta
  /preview <formato> <mis 6> | <sus 6>    Play! Pokémon: qué 3 llevar
Pokémon: 'Medicham' o 'Medicham:COUNTER/ICE_PUNCH/PSYCHIC'. Formatos: gbl-great, gbl-ultra, gbl-master, pp-championship, pp-laic2027, copa:pc."""


def parse_pokemon(token: str) -> dict[str, Any]:
    token = token.strip()
    if ":" in token:
        name, moves = token.split(":", 1)
        parts = [m.strip() for m in moves.split("/") if m.strip()]
        spec: dict[str, Any] = {"name": name.strip()}
        if parts:
            spec["fast_move"] = parts[0]
            if len(parts) > 1:
                spec["charged_moves"] = parts[1:3]
        return spec
    return {"name": token}


def parse_team(text: str) -> list[dict[str, Any]]:
    return [parse_pokemon(t) for t in text.split(",") if t.strip()]


def _pct(x: float) -> str:
    return f"{100 * x:.0f} %"


_ROLE_ES = {"lead": "lead", "switch": "switch", "closer": "closer"}


def set_line(x: dict[str, Any], prefix: str = "   · ") -> str:
    """'Nombre: RÁPIDO | CARGADO1, CARGADO2' (avisa si la especie solo puede aprender un cargado)."""
    line = f"{prefix}{x['name']}{' (base)' if x.get('seed') else ''}: {x['fastMove']} | {', '.join(x['chargedMoves'])}"
    if x.get("onlyOneCharged"):
        line += " (solo puede aprender 1 cargado)"
    elif len(x["chargedMoves"]) < 2:
        line += " (PvPoke recomienda 1 solo cargado)"
    if x.get("metaRank"):
        line += f" (#{x['metaRank']} PvPoke)"
    return line


def _team_block(i: int, t: dict[str, Any], compact: bool = False) -> list[str]:
    m = t["metrics"]
    names = ", ".join(x["speciesId"] + ("*" if x.get("seed") else "") for x in t["members"])
    metrics = (f"puntuación {m['teamScore']}/1000 · cobertura {_pct(m['coverage'])}, doble {_pct(m['robustCoverage'])}"
               + (f", triple {_pct(m['tripleCoverage'])}" if "tripleCoverage" in m else ""))
    roles = ", ".join(f"{k} {v['speciesId']}" for k, v in t["roles"].items()) if t.get("roles") else ""
    alts = ", ".join(f"{a['speciesId']} ({a['teamScore']})" for a in t.get("altLeads", []))
    if compact:
        return [f"{i}) {names} — {metrics}" + (f"; {roles}" if roles else "") + (f"; otros leads: {alts}" if alts else "")]
    out = [f"{i}) {names}", f"   {metrics}"]
    if roles:
        out.append("   roles: " + roles)
    if alts:
        out.append("   mismo cambio y cierre con otro lead: " + alts)
    for x in t["members"]:
        out.append(set_line(x))
    if t.get("uncovered"):
        out.append("   sin respuesta: " + ", ".join(f"{u['opponent']} ({u['bestRating']})" for u in t["uncovered"][:4]))
    if t.get("bestTrios"):
        out.append("   mejor trío: " + ", ".join(t["bestTrios"][0]["members"]))
    return out


def render(tool: str, r: dict[str, Any]) -> str:
    if "error" in r:
        return f"Error: {r['error']}"
    L: list[str] = [f"Nota: {n}" for n in r.get("interpretations", [])]
    if tool == "top_rankings":
        L.append(f"Ranking PvPoke — {r['format']} / {r['category']} (gamemaster {r['gamemaster']})")
        for x in r["rankings"]:
            L.append(f"{x['rank']:>4}. {x['name']:<28} {x['score']:>5}  {'/'.join(x['moveset'])}")
        L.append(r["note"])
    elif tool == "simulate_battle":
        L.append(f"A: {r['a']['name']} {r['a']['fastMove']} | {', '.join(r['a']['chargedMoves'])}  (PC {r['a']['stats']['cp']})")
        L.append(f"B: {r['b']['name']} {r['b']['fastMove']} | {', '.join(r['b']['chargedMoves'])}  (PC {r['b']['stats']['cp']})")
        for s, x in r["results"].items():
            ra = x["ratings"][0]
            L.append(f"  Escudos {s}: rating A = {ra} ({'gana A' if ra > 500 else 'gana B' if ra < 500 else 'empate'}), PS restantes {x['hpLeft']}")
            for line in x.get("log", []):
                L.append(f"     {line}")
        L.append(r["note"])
    elif tool == "analyze_team":
        m = r["metrics"]
        L.append(f"Formato {r['format']['key']} — meta top {r['metaSize']} — escenarios {', '.join(r['scenarios'])}")
        L.append(f"Cobertura {_pct(m['coverage'])} | cobertura doble {_pct(m['robustCoverage'])} | puntuación de equipo {m['teamScore']}")
        for w in r["warnings"]:
            L.append(f"  ⚠ {w}")
        for p in r["members"]:
            worst = ", ".join("%s (%d)" % (x["opponent"], x["rating"]) for x in p["worstMatchups"][:3])
            pk = p["pokemon"]
            L.append(f"- {pk['name']} ({pk['fastMove']} | {', '.join(pk['chargedMoves'])}): rating medio {p['avgRating']}, "
                     f"gana a {p['winsVsMeta']}/{r['metaSize']}; peores: {worst}")
        L.append("Amenazas (ningún o un solo miembro gana):")
        for t in r["threats"][:8]:
            L.append(f"  #{t['metaRank']:<3} {t['name']:<26} mejor respuesta {t['bestAnswer']} ({t['bestRating']}), ganan {t['membersThatWin']}")
        tp = r["typeProfile"]
        L.append(f"Debilidades compartidas: {', '.join(tp['sharedWeaknesses']) or 'ninguna'}; "
                 f"tipos sin resistencia en el equipo: {', '.join(tp['unresistedTypes']) or 'ninguno'}")
        for t in r.get("bestTrios", []):
            L.append(f"  Trío {', '.join(t['members'])}: cobertura {_pct(t['coverage'])}, puntuación {t['teamScore']}")
    elif tool == "suggest_team_members":
        c = r["current"]
        L.append(f"Equipo actual: cobertura {_pct(c['coverage'])}, puntuación {c['teamScore']} (meta top {r['metaSize']})")
        for s in r["suggestions"]:
            L.append(f"- {s['pokemon']['name']} (#{s['metaRank']}, {s['pokemon']['fastMove']} | {', '.join(s['pokemon']['chargedMoves'])}): "
                     f"cobertura {_pct(s['coverage'])} ({s['deltaCoverage']:+.3f}), puntuación {s['teamScore']} ({s['deltaTeamScore']:+d})")
    elif tool == "find_counters":
        L.append(f"Counters de {r['target']['name']} en {r['format']}:")
        for c in r["counters"]:
            L.append(f"- {c['pokemon']['name']:<28} medio {c['avg']}  {c['ratings']}")
    elif tool == "team_preview":
        a, b = r["recommendedMaximin"], r["recommendedAverage"]
        L.append(f"Trío más seguro (maximin): {', '.join(a['trio'])} — peor caso {a['worstCase']} vs {', '.join(a['worstAgainst'])}, media {a['average']}")
        L.append(f"Trío de mejor media: {', '.join(b['trio'])} — media {b['average']}, peor caso {b['worstCase']}")
        L.append("Otros tríos (por peor caso):")
        for k, x in enumerate(r.get("allTrios", [])[:8], 1):
            L.append(f"  {k}) {', '.join(x['trio'])} — peor caso {x['worstCase']}, media {x['average']}")
        L.append("Sus Pokémon peor respondidos por mi equipo:")
        for t in r["theirThreats"][:4]:
            L.append(f"  {t['opponent']}: mi mejor respuesta {t['myBestAnswer']} ({t['bestRating']}), ganan {t['myMembersThatWin']}")
        L.append("Heurística, no solución exacta del 3v3 (ver README).")
    elif tool == "pokemon_info":
        b = r["defaultBuild"]
        L.append(f"{r['name']} (#{r['dex']}) — tipos {'/'.join(r['types'])} — base {r['baseStats']}")
        L.append(f"Formato {r['format']}: {'legal' if r['legalInFormat'] else 'NO legal'} ({r['legalityNote']})")
        st = b["stats"]
        L.append(f"Build por defecto: nivel {st['level']} IVs {st['ivs']} PC {st['cp']} | {b['fastMove']} | {', '.join(b['chargedMoves'])}")
        L.append("Débil a: " + ", ".join(f"{t} x{v}" for t, v in r["weaknesses"].items()))
        L.append("Resiste: " + ", ".join(f"{t} x{v}" for t, v in r["resistances"].items()))
        L.append("Rápidos: " + ", ".join(m["id"] + ("*" if m["elite"] else "") for m in r["fastMoves"]))
        L.append("Cargados: " + ", ".join(m["id"] + ("*" if m["elite"] else "") for m in r["chargedMoves"]) + "   (* = élite)")
        pv = r.get("pvpoke")
        if pv:
            L.append(f"PvPoke: puesto {pv['rank']}, puntuación {pv['score']}, roles {pv['roleScores']}")
            L.append(f"Mejores enfrentamientos: {', '.join(m['opponent'] for m in pv['topMatchups'] or [])}")
            L.append(f"Principales counters: {', '.join(m['opponent'] for m in pv['topCounters'] or [])}")
        else:
            L.append("Sin entrada en el ranking de PvPoke para este formato.")
    elif tool == "build_team" and r.get("mode") != "pool":
        L.append(f"Equipos construidos para {r['format']} a partir de {', '.join(r['seeds'])} "
                 f"({r['candidatesEvaluated']} candidatos del ranking de PvPoke, meta top {r['metaSize']}):")
        for w in r["warnings"]:
            L.append(f"  ⚠ {w}")
        for i, t in enumerate(r["teams"], 1):
            L += _team_block(i, t, compact=i > 3)
        if len(r["teams"]) > 3:
            L.append("(Desde la 4.ª alternativa se resume en una línea; los ataques son los de PvPoke: usa «✎ Ataques / Guardar».)")
        if r.get("orderedBy") == "coverage":
            L.append("Ordenados por cobertura (Play! Pokémon): primero los que tienen respuesta para más rivales, "
                     "luego doble y triple respuesta; la puntuación desempata. Ver README.")
        else:
            L.append("Ordenados de mayor a menor puntuación de equipo (media ponderada del mejor rating contra cada rival "
                     "del meta, 0-1000; 500 = empate). Equipos con el mismo cambio y cierre cuentan como uno: se muestra "
                     "el mejor y los otros leads posibles. Ver README.")
    elif tool == "practice_teams" or (tool == "build_team" and r.get("mode") == "pool"):
        L.append(f"Equipos de {r['format']} solo con tus Pokémon: {len(r['practiceTeams'])} de "
                 f"{r.get('distinctTeams', '?')} distintos (las {r.get('totalTrios', '?')} combinaciones de 3, agrupando las que "
                 "comparten cambio y cierre), de mayor a menor puntuación.")
        if r["notInFormat"]:
            L.append("  No legales en ese formato: " + ", ".join(r["notInFormat"]))
        L.append("Ataques de tu equipo:")
        L += [set_line(x) for x in r.get("sets", [])]
        for i, t in enumerate(r["practiceTeams"], 1):
            blk = _team_block(i, t, compact=True)
            if t.get("uncovered"):
                blk[-1] += "; sin respuesta: " + ", ".join(u["opponent"] for u in t["uncovered"][:3])
            L += blk
        L.append(r["note"])
    elif tool == "improve_team":
        c = r["current"]
        L.append(f"Equipo actual en {r['format']}: cobertura {_pct(c['coverage'])}, doble {_pct(c['robustCoverage'])}"
                 + (f", triple {_pct(c['tripleCoverage'])}" if "tripleCoverage" in c else "") + f", puntuación {c['teamScore']}")
        for w in r["warnings"]:
            L.append(f"  ⚠ {w}")
        L += [set_line(x) for x in r.get("sets", [])]
        L.append("Aporte de cada miembro (cuánto empeora el equipo si lo quitas), de menor a mayor:")
        for m in r["members"]:
            k = m["contribution"]
            L.append(f"- {m['member']}: cobertura {k['coverage']:+.3f}, doble {k['robustCoverage']:+.3f}, puntuación {k['teamScore']:+d}")
            for x in m["replacements"]:
                L.append(f"    → {x['name']} (#{x['metaRank']}, {x['fastMove']} | {', '.join(x['chargedMoves'])}): "
                         f"cobertura {x['deltaCoverage']:+.3f}, doble {x['deltaRobust']:+.3f}, puntuación {x['deltaTeamScore']:+d}")
            if not m["replacements"]:
                L.append("    → ningún candidato lo mejora")
        b = r["recommendedSwap"]
        L.append(f"Cambio recomendado: sacar {b['out']} y meter {b['in']} (cobertura {b['deltaCoverage']:+.3f}, "
                 f"doble {b['deltaRobust']:+.3f}, puntuación {b['deltaTeamScore']:+d})." if b else
                 "Ningún cambio individual mejora el equipo con estos criterios.")
    elif tool == "team_report":
        L.append(f"Fortalezas y debilidades en {r['format']} (meta top {r['metaSize']}):")
        L += [set_line(x) for x in r.get("sets", [])]
        L.append("FORTALEZAS")
        L += [f"+ {x}" for x in r["strengths"]]
        L.append("DEBILIDADES")
        L += [f"- {x}" for x in r["weaknesses"]]
        if r.get("roles"):
            L.append("Roles sugeridos (puntuaciones de rol de PvPoke): " + ", ".join(
                f"{_ROLE_ES[k]} {v['speciesId']} ({v['pvpokeRoleScore']})" for k, v in r["roles"].items()))
    elif tool == "list_formats":
        for f in r["formats"]:
            L.append(f"{f['key']:<28} {f['title']}  (PC {f['cp']}, equipo {f['teamSize']})")
    else:
        return json.dumps(r, ensure_ascii=False, indent=1)
    return "\n".join(L)


def _looks_like_format(tok: str) -> bool:
    if tok.startswith(("gbl-", "pp-")):
        return True
    cup, _, cp = tok.partition(":")
    return bool(cup) and cp.isdigit()


def _split_trailing_format(text: str) -> tuple[str, str | None]:
    parts = text.strip().rsplit(" ", 1)
    if len(parts) == 2 and _looks_like_format(parts[1]):
        return parts[0].strip(), parts[1]
    return text.strip(), None


def run_command(tb: Toolbox, line: str) -> str:
    line = line.strip()
    if not line.startswith("/"):
        from .nlu import answer  # texto libre: intérprete sin IA
        return answer(tb, line)
    cmd, _, rest = line[1:].partition(" ")
    rest = rest.strip()
    cmd = cmd.lower()
    try:
        if cmd in ("ayuda", "help", "h"):
            return HELP
        if cmd in ("formatos", "formats"):
            return render("list_formats", tb.list_formats())
        if cmd in ("estado", "status"):
            return render("data_status", tb.data_status())
        if cmd == "top":
            a = shlex.split(rest)
            fmt = a[0] if a else None
            n = int(a[1]) if len(a) > 1 else 20
            cat = a[2] if len(a) > 2 else "overall"
            return render("top_rankings", tb.top_rankings(fmt, cat, n))
        if cmd == "info":
            name, fmt = _split_trailing_format(rest)
            return render("pokemon_info", tb.pokemon_info(name, fmt))
        if cmd in ("ataque", "move"):
            return render("move_info", tb.move_info(rest))
        if cmd == "sim":
            left, _, right = rest.partition(" vs ")
            right, fmt = _split_trailing_format(right)
            return render("simulate_battle", tb.simulate_battle(parse_pokemon(left), parse_pokemon(right), fmt))
        if cmd in ("equipo", "team"):
            fmt, _, team = rest.partition(" ")
            return render("analyze_team", tb.analyze_team(parse_team(team), fmt))
        if cmd in ("sugerir", "suggest", "armar", "build"):
            fmt, _, team = rest.partition(" ")
            return render("build_team", tb.call("build_team", {"seeds": parse_team(team), "format": fmt, "alternatives": 5}))
        if cmd == "counters":
            fmt, _, target = rest.partition(" ")
            return render("find_counters", tb.find_counters(parse_pokemon(target), fmt))
        if cmd == "preview":
            fmt, _, teams = rest.partition(" ")
            mine, _, theirs = teams.partition("|")
            return render("team_preview", tb.team_preview(parse_team(mine), parse_team(theirs), fmt))
    except (ValueError, IndexError) as exc:
        return f"Error: {exc}\n\n{HELP}"
    return f"Comando desconocido: /{cmd}\n\n{HELP}"
