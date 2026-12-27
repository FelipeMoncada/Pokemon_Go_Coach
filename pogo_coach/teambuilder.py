"""Construcción y corrección de equipos.

Fuentes y criterios (explícitos para poder discutirlos):

* Candidatos: los primeros N del ranking de PvPoke del formato (legales en la copa), con el
  set de ataques recomendado por PvPoke.
* Rivales (meta): los primeros M del mismo ranking, ponderados por su puntuación de PvPoke.
* Enfrentamientos: rating de nuestro simulador promediado en los escenarios 0-0, 1-1 y 2-2.
* Orden de los equipos (y objetivo de la búsqueda), según el formato:
  - **GBL (3 Pokémon):** de mayor a menor **puntuación de equipo** (media ponderada, sobre el meta,
    del mejor rating del equipo contra cada rival; 0-1000, 500 = empate); desempatan la cobertura y
    la cobertura doble.
  - **Play! Pokémon (6):** primero la **cobertura** (fracción ponderada del meta a la que al menos un
    miembro gana), luego la doble, la triple y por último la puntuación: con listas abiertas y 3 de 6
    por juego importa tener respuesta para cada rival más que el promedio.
* En GBL un equipo se define por su **cambio seguro y su cierre**: esos dos se eligen por cobertura
  (cubren lo que pierde el lead). Dos propuestas con el mismo switch y closer cuentan como el mismo
  equipo; se muestra la mejor y los otros leads posibles. Los roles salen de la asignación de abajo.
* Roles en GBL (lead, switch, closer): asignación que maximiza la suma de las puntuaciones de
  rol de PvPoke (``scores`` = leads, closers, switches, chargers, attackers, consistency).
* Nunca se repite un número de Pokédex (obligatorio en Play! Pokémon; en GBL evita equipos
  redundantes).
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from typing import Any

from .analysis import (DEFAULT_SCENARIOS, Format, MetaEntry, analyze_team, avg_rating, get_meta,
                       legality_warnings, team_metrics, type_profile)
from .battle import Build
from .gamemaster import GameMaster

ROLE_INDEX = {"lead": 0, "closer": 1, "switch": 2}
ROLE_ES = {"lead": "abridor (lead)", "switch": "cambio (switch)", "closer": "cierre (closer)"}


@dataclass
class _Row:
    build: Build
    ratings: list[int]          # contra cada rival del meta
    meta_rank: int | None = None


class _Pool:
    """Precalcula los ratings de miembros y candidatos contra el meta una sola vez."""

    def __init__(self, gm: GameMaster, fmt: Format, n_meta: int, n_candidates: int,
                 scenarios: tuple[str, ...] = DEFAULT_SCENARIOS):
        self.gm, self.fmt, self.scenarios = gm, fmt, scenarios
        self.meta_obj = get_meta(gm, fmt)
        self.meta: list[MetaEntry] = self.meta_obj.entries(n_meta)
        self.w = [e.score for e in self.meta]
        self.wsum = sum(self.w) or 1.0
        self._cands: list[_Row] | None = None
        self.n_candidates = n_candidates
        self.by_score = fmt.team_size == 3      # GBL: ordenar por puntuación; Play! Pokémon: por cobertura

    def row(self, b: Build, rank: int | None = None) -> _Row:
        return _Row(b, [avg_rating(b, e.build, self.scenarios) for e in self.meta], rank)

    def candidates(self, exclude_dex: set[int]) -> list[_Row]:
        if self._cands is None:
            self._cands = []
            for e in self.meta_obj.entries(self.n_candidates):
                if self.gm.cup_allows(e.build.species, self.fmt.cup, self.fmt.cp)[0]:
                    self._cands.append(self.row(e.build, e.rank))
        return [c for c in self._cands if c.build.species.dex not in exclude_dex]

    def score(self, rows: list[_Row]) -> tuple[float, ...]:
        """(cobertura, cobertura doble[, cobertura triple], puntuación de equipo); comparable como tupla."""
        cov = rob = tri = ts = 0.0
        for j, w in enumerate(self.w):
            col = [r.ratings[j] for r in rows]
            wins = sum(x > 500 for x in col)
            cov += w * (wins >= 1)
            rob += w * (wins >= 2)
            tri += w * (wins >= 3)
            ts += w * max(col)
        if len(rows) > 3:
            return (round(cov / self.wsum, 3), round(rob / self.wsum, 3), round(tri / self.wsum, 3),
                    round(ts / self.wsum, 1))
        return (round(cov / self.wsum, 3), round(rob / self.wsum, 3), round(ts / self.wsum, 1))

    def key(self, s: tuple[float, ...]) -> tuple[float, ...]:
        return rank_key(s, self.by_score)

    def role_scores(self, sid: str) -> list[float]:
        r = self.meta_obj.by_id.get(sid)
        return list(r.get("scores", [])) if r else []


def rank_key(s: tuple[float, ...], by_score: bool = True) -> tuple[float, ...]:
    """Clave de orden. by_score (GBL): puntuación primero, luego cobertura y doble. Si no (Play! Pokémon):
    cobertura, doble, (triple) y puntuación al final, que es el orden natural de la tupla."""
    return (s[-1],) + tuple(s[:-1]) if by_score else tuple(s)


def _metrics_dict(s: tuple[float, ...]) -> dict[str, float]:
    d = {"coverage": s[0], "robustCoverage": s[1], "teamScore": round(s[-1])}
    if len(s) == 4:
        d["tripleCoverage"] = s[2]
    return d


def assign_roles(pool: _Pool, builds: list[Build]) -> dict[str, Any] | None:
    """Asigna lead/switch/closer a un trío maximizando las puntuaciones de rol de PvPoke."""
    if len(builds) != 3:
        return None
    best, best_val = None, -1.0
    for perm in itertools.permutations(builds):
        val = 0.0
        for role, b in zip(("lead", "switch", "closer"), perm):
            sc = pool.role_scores(b.species.species_id)
            val += sc[ROLE_INDEX[role]] if len(sc) > ROLE_INDEX[role] else 0.0
        if val > best_val:
            best, best_val = perm, val
    out = {}
    for role, b in zip(("lead", "switch", "closer"), best):
        sc = pool.role_scores(b.species.species_id)
        out[role] = {"speciesId": b.species.species_id, "name": b.species.name,
                     "pvpokeRoleScore": sc[ROLE_INDEX[role]] if len(sc) > ROLE_INDEX[role] else None}
    return out


def moveset(b: Build, rank: int | None = None, seed: bool = False) -> dict[str, Any]:
    """Set completo de un miembro (rápido + todos sus cargados) para mostrar y guardar."""
    return {"speciesId": b.species.species_id, "name": b.species.name, "fastMove": b.fast.move_id,
            "chargedMoves": [m.move_id for m in b.charged], "metaRank": rank, "seed": seed,
            # algunos Pokémon solo pueden aprender un ataque cargado (p. ej. Pyukumuku: Mirror Coat)
            "onlyOneCharged": len(b.species.charged_moves) == 1}


def _group_by_backline(pool: _Pool, ordered: list[list[_Row]], n: int) -> list[tuple[list[_Row], dict, list]]:
    """GBL: agrupa equipos (ya ordenados del mejor al peor) que comparten cambio seguro y cierre.

    Devuelve hasta n grupos (equipo representativo = el mejor del grupo, sus roles y los otros leads
    posibles con su puntuación). Se recorren todas las propuestas para completar los leads alternativos.
    """
    groups: dict[frozenset, list] = {}
    order: list[frozenset] = []
    for rows in ordered:
        roles = assign_roles(pool, [r.build for r in rows])
        back = frozenset((roles["switch"]["speciesId"], roles["closer"]["speciesId"]))
        if back not in groups:
            if len(order) >= n:
                continue                    # ya hay n equipos distintos: solo se completan leads
            groups[back] = [rows, roles, []]
            order.append(back)
        else:
            g = groups[back]
            lead = roles["lead"]["speciesId"]
            if lead != g[1]["lead"]["speciesId"] and all(x["speciesId"] != lead for x in g[2]) and len(g[2]) < 5:
                g[2].append({"speciesId": lead, "name": roles["lead"]["name"], "teamScore": round(pool.score(rows)[-1])})
    return [tuple(groups[b]) for b in order]


def _team_summary(pool: _Pool, rows: list[_Row], seeds: set[str], roles: dict | None = None,
                  alt_leads: list | None = None) -> dict[str, Any]:
    s = pool.score(rows)
    threats = []
    for j, e in enumerate(pool.meta):
        best = max(r.ratings[j] for r in rows)
        if best <= 500:
            threats.append((e.score * (600 - best), e.build.species.species_id, best))
    threats.sort(reverse=True)
    out = {
        "members": [moveset(r.build, r.meta_rank, r.build.species.species_id in seeds) for r in rows],
        "metrics": _metrics_dict(s),
        "uncovered": [{"opponent": sid, "bestRating": best} for _, sid, best in threats[:5]],
        "typeProfile": {k: v for k, v in type_profile([r.build for r in rows]).items() if k != "defensive"},
    }
    if pool.fmt.team_size == 3 and len(rows) == 3:
        out["roles"] = roles or assign_roles(pool, [r.build for r in rows])
        if alt_leads:
            out["altLeads"] = alt_leads
    return out


def _search(pool: _Pool, seeds: list[_Row], cands: list[_Row], k: int, beam: int = 8,
            exhaustive_limit: int = 6000) -> list[list[_Row]]:
    """Mejores combinaciones de k candidatos (distinto número de Pokédex) que completan las semillas."""
    def ok(combo):
        dex = [c.build.species.dex for c in combo]
        return len(dex) == len(set(dex))

    n = len(cands)
    total = 1
    for i in range(k):
        total = total * (n - i) // (i + 1)
    if total <= exhaustive_limit:
        scored = [(pool.score(seeds + list(c)), list(c)) for c in itertools.combinations(cands, k) if ok(c)]
    else:
        # búsqueda en haz + mejora local por intercambios
        states: list[list[_Row]] = [[]]
        for _ in range(k):
            nxt: dict[frozenset, tuple] = {}
            for st in states:
                used = {c.build.species.dex for c in st}
                for c in cands:
                    if c.build.species.dex in used:
                        continue
                    combo = st + [c]
                    key = frozenset(x.build.species.species_id for x in combo)
                    if key not in nxt:
                        nxt[key] = (pool.score(seeds + combo), combo)
            states = [c for _, c in sorted(nxt.values(), key=lambda x: pool.key(x[0]), reverse=True)[:beam]]
        scored = [(pool.score(seeds + st), st) for st in states]  # alternativas aunque la mejora local converja
        for st in states:
            best = (pool.score(seeds + st), st)
            improved = True
            while improved:
                improved = False
                for i in range(len(best[1])):
                    used = {c.build.species.dex for j, c in enumerate(best[1]) if j != i}
                    for c in cands:
                        if c.build.species.dex in used or c in best[1]:
                            continue
                        trial = best[1][:i] + [c] + best[1][i + 1:]
                        s = pool.score(seeds + trial)
                        if pool.key(s) > pool.key(best[0]):
                            best, improved = (s, trial), True
            scored.append(best)
    scored.sort(key=lambda x: pool.key(x[0]), reverse=True)
    out, seen = [], set()
    for _, combo in scored:
        key = frozenset(c.build.species.species_id for c in combo)
        if key in seen:
            continue
        seen.add(key)
        out.append(combo)
    return out


def build_team(gm: GameMaster, fmt: Format, seeds: list[Build], alternatives: int = 3, n_candidates: int = 80,
               n_meta: int = 50) -> dict[str, Any]:
    size = fmt.team_size
    if not seeds:
        raise ValueError("Indica al menos un Pokémon como base.")
    if len(seeds) >= size:
        raise ValueError(f"El formato {fmt.key} usa equipos de {size}; con {len(seeds)} ya está completo "
                         "(usa el análisis o las correcciones).")
    dex = [s.species.dex for s in seeds]
    if len(dex) != len(set(dex)):
        raise ValueError("Hay Pokémon base con el mismo número de Pokédex.")
    pool = _Pool(gm, fmt, n_meta, n_candidates)
    seed_rows = [pool.row(s, next((e.rank for e in pool.meta if e.build.species.species_id == s.species.species_id), None))
                 for s in seeds]
    cands = pool.candidates(set(dex))
    k = size - len(seeds)
    combos = _search(pool, seed_rows, cands, k, beam=max(8, 2 * alternatives))
    seed_ids = {s.species.species_id for s in seeds}
    if size == 3:
        grouped = _group_by_backline(pool, [seed_rows + c for c in combos], max(1, alternatives))
        teams = [_team_summary(pool, rows, seed_ids, roles, alts) for rows, roles, alts in grouped]
        combos = [rows[len(seed_rows):] for rows, _, _ in grouped]
    else:
        teams = [_team_summary(pool, seed_rows + c, seed_ids) for c in combos[:max(1, alternatives)]]
    if size > 3:
        for t, c in zip(teams, combos):
            rows = seed_rows + c
            trios = sorted(((pool.score(list(tr)), [r.build.species.species_id for r in tr])
                            for tr in itertools.combinations(rows, 3)), key=lambda x: pool.key(x[0]), reverse=True)[:3]
            t["bestTrios"] = [{"members": m, **_metrics_dict(s)} for s, m in trios]
    return {"format": fmt.key, "seeds": [s.species.species_id for s in seeds], "teams": teams,
            "candidatesEvaluated": len(cands), "metaSize": len(pool.meta),
            "orderedBy": "teamScore" if pool.by_score else "coverage", "groupedByBackline": size == 3,
            "warnings": legality_warnings(gm, fmt, seeds)}


def improve_team(gm: GameMaster, fmt: Format, members: list[Build], n_candidates: int = 80, n_meta: int = 50,
                 top: int = 3) -> dict[str, Any]:
    """Qué miembro aporta menos y por quién conviene cambiarlo."""
    if len(members) < 2:
        raise ValueError("Se necesitan al menos 2 Pokémon para proponer cambios.")
    pool = _Pool(gm, fmt, n_meta, n_candidates)
    rows = [pool.row(m) for m in members]
    base = pool.score(rows)
    per_member = []
    for i, r in enumerate(rows):
        rest = rows[:i] + rows[i + 1:]
        without = pool.score(rest)
        used = {x.build.species.dex for x in rest}
        options = []
        for c in pool.candidates(used):
            if c.build.species.species_id == r.build.species.species_id:
                continue
            s = pool.score(rest + [c])
            if pool.key(s) > pool.key(base):
                options.append((s, c))
        options.sort(key=lambda x: pool.key(x[0]), reverse=True)
        per_member.append({
            "member": r.build.species.species_id,
            "contribution": {"coverage": round(base[0] - without[0], 3), "robustCoverage": round(base[1] - without[1], 3),
                             "teamScore": round(base[-1] - without[-1])},
            "replacements": [{"speciesId": c.build.species.species_id, "name": c.build.species.name,
                              "fastMove": c.build.fast.move_id, "chargedMoves": [m.move_id for m in c.build.charged],
                              "metaRank": c.meta_rank, **_metrics_dict(s),
                              "deltaCoverage": round(s[0] - base[0], 3), "deltaRobust": round(s[1] - base[1], 3),
                              "deltaTeamScore": round(s[-1] - base[-1])} for s, c in options[:top]],
        })
    order = ("teamScore", "coverage", "robustCoverage") if pool.by_score else ("coverage", "robustCoverage", "teamScore")
    per_member.sort(key=lambda m: tuple(m["contribution"][k] for k in order))
    best_swap = None
    for m in per_member:
        if m["replacements"]:
            r0 = m["replacements"][0]
            key = tuple(r0[k] for k in order)
            if best_swap is None or key > best_swap[0]:
                best_swap = (key, {"out": m["member"], "in": r0["speciesId"], **{k: r0[k] for k in (
                    "coverage", "robustCoverage", "teamScore", "deltaCoverage", "deltaRobust", "deltaTeamScore")}})
    return {"format": fmt.key, "current": _metrics_dict(base), "members": per_member,
            "sets": [moveset(m) for m in members],
            "recommendedSwap": best_swap[1] if best_swap else None, "metaSize": len(pool.meta),
            "warnings": legality_warnings(gm, fmt, members)}


def team_report(gm: GameMaster, fmt: Format, members: list[Build], n_meta: int = 50) -> dict[str, Any]:
    """Fortalezas y debilidades, con el dato que respalda cada afirmación."""
    a = analyze_team(gm, fmt, members, n_meta=n_meta)
    meta = get_meta(gm, fmt).entries(n_meta)
    by_scen = {s: team_metrics(members, meta, (s,)) for s in DEFAULT_SCENARIOS}
    strengths: list[str] = []
    weaknesses: list[str] = []
    m = a["metrics"]
    strengths.append(f"Gana con al menos un miembro al {m['coverage']:.0%} del meta ponderado "
                     f"(top {a['metaSize']}); con dos o más, al {m['robustCoverage']:.0%}.")
    best = max(a["members"], key=lambda x: x["avgRating"])
    strengths.append(f"Miembro más sólido: {best['pokemon']['name']} (rating medio {best['avgRating']}, "
                     f"gana a {best['winsVsMeta']}/{a['metaSize']}).")
    tp = type_profile(members)
    resisted = [t for t, v in tp["defensive"].items() if sum(x < 1 for x in v) >= 2 and not any(x > 1 for x in v)]
    if resisted:
        strengths.append("Tipos que el equipo absorbe bien (≥2 resisten, ninguno débil): " + ", ".join(resisted) + ".")
    M = [[avg_rating(b, e.build) for e in meta] for b in members]
    double = [e.build.species.name for j, e in enumerate(meta[:15]) if sum(M[i][j] > 500 for i in range(len(members))) >= 2]
    if double:
        strengths.append("Del top 15 del meta, tiene doble respuesta contra: " + ", ".join(double) + ".")

    zero = [t for t in a["threats"] if t["membersThatWin"] == 0]
    if zero:
        weaknesses.append("Sin respuesta (ningún miembro gana): " + ", ".join(
            f"{t['name']} (#{t['metaRank']}, mejor {t['bestRating']})" for t in zero[:6]) + ".")
    single = [t for t in a["threats"] if t["membersThatWin"] == 1 and t["metaRank"] <= 25]
    if single:
        weaknesses.append("Dependencia de un solo miembro: " + ", ".join(
            f"{t['name']} solo lo gana {t['bestAnswer']}" for t in single[:5]) + ".")
    if tp["sharedWeaknesses"]:
        weaknesses.append("Debilidades compartidas (≥2 débiles y nadie resiste): " + ", ".join(tp["sharedWeaknesses"]) + ".")
    if tp["unresistedTypes"]:
        weaknesses.append("Tipos que nadie resiste: " + ", ".join(tp["unresistedTypes"]) + ".")
    c0, c2 = by_scen["0-0"]["coverage"], by_scen["2-2"]["coverage"]
    if abs(c0 - c2) >= 0.1:
        better = "con escudos (2-2)" if c2 > c0 else "sin escudos (0-0)"
        weaknesses.append(f"Sensible a los escudos: cobertura 0-0 = {c0:.0%}, 2-2 = {c2:.0%}; rinde mejor {better}.")
    for w in a["warnings"]:
        weaknesses.append("Legalidad: " + w)
    roles = None
    if fmt.team_size == 3 and len(members) == 3:
        roles = assign_roles(_Pool(gm, fmt, n_meta, 0), members)
    return {"format": fmt.key, "metrics": m, "byShieldScenario": by_scen, "strengths": strengths,
            "sets": [moveset(b) for b in members],
            "weaknesses": weaknesses or ["No se detectaron carencias con estos criterios."], "roles": roles,
            "metaSize": a["metaSize"]}


def build_from_pool(gm: GameMaster, members: list[Build], gbl_fmt: Format, top: int = 3,
                    n_meta: int = 50) -> dict[str, Any]:
    """«Armar equipo» solo con mis Pokémon: los mejores equipos de 3 de GBL usando únicamente los dados
    (por ejemplo, el equipo de 6 de Play! Pokémon para practicar en GBL)."""
    if gbl_fmt.team_size != 3:
        raise ValueError("«Solo con mis Pokémon» arma equipos de GBL (de 3): elige un formato de GBL.")
    return practice_from_pp(gm, members, gbl_fmt, top, n_meta)


def practice_from_pp(gm: GameMaster, pp_members: list[Build], gbl_fmt: Format, top: int = 3,
                     n_meta: int = 50) -> dict[str, Any]:
    """Mejores equipos de 3 en GBL con los Pokémon dados (p. ej. un equipo de Play! Pokémon)."""
    if len(pp_members) < 3:
        raise ValueError("Se necesitan al menos 3 Pokémon.")
    if len(pp_members) > 12:
        raise ValueError("Como máximo 12 Pokémon.")
    pool = _Pool(gm, gbl_fmt, n_meta, 0)
    rows, illegal = [], []
    for b in pp_members:
        if gm.cup_allows(b.species, gbl_fmt.cup, gbl_fmt.cp)[0]:
            rows.append(pool.row(b))
        else:
            illegal.append(b.species.species_id)
    trios = sorted(((pool.score(list(t)), list(t)) for t in itertools.combinations(rows, 3)),
                   key=lambda x: pool.key(x[0]), reverse=True)
    all_groups = _group_by_backline(pool, [t for _, t in trios], len(trios))
    out = [_team_summary(pool, t, set(), roles, alts) for t, roles, alts in all_groups[:top]]
    return {"format": gbl_fmt.key, "source": [b.species.species_id for b in pp_members], "practiceTeams": out,
            "totalTrios": len(trios), "distinctTeams": len(all_groups), "sets": [moveset(b) for b in pp_members],
            "notInFormat": illegal, "metaSize": len(pool.meta),
            "mode": "pool", "orderedBy": "teamScore", "groupedByBackline": True,
            "note": "En GBL no ves el equipo rival antes de empezar (en Play! Pokémon sí): el lead pesa más."}
