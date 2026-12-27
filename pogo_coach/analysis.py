"""Formatos, meta y análisis de equipos (GBL y Play! Pokémon).

Definiciones de métricas (todas sobre el top-N del ranking de PvPoke del formato):

* ``rating``: puntuación de combate 0-1000 de nuestro simulador, promediada en los
  escenarios de escudos elegidos (por defecto 0-0, 1-1, 2-2). >500 = victoria.
* ``peso`` de un rival del meta: su puntuación global de PvPoke (0-100). Es un
  supuesto: aproxima "probabilidad de encontrarlo", pero PvPoke NO publica datos
  de uso real.
* ``cobertura``: suma de pesos de rivales a los que al menos un miembro gana,
  dividida por la suma total de pesos.
* ``puntuación de equipo``: media ponderada, sobre el meta, del mejor rating del
  equipo contra cada rival (cuánto "responde" el equipo a cada amenaza).
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from . import data
from .battle import SCENARIOS, Build, make_build, rating
from .gamemaster import TYPES, GameMaster, Species, effectiveness

DEFAULT_SCENARIOS = ("0-0", "1-1", "2-2")


@dataclass(frozen=True)
class Format:
    key: str
    title: str
    cup: str            # copa en el gamemaster (reglas de legalidad)
    rankings_cup: str   # copa cuyos rankings se usan
    cp: int
    team_size: int      # 3 en GBL, hasta 6 en Play! Pokémon
    pick: int = 3
    unique_dex: bool = False
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "title": self.title, "cup": self.cup, "rankingsCup": self.rankings_cup,
                "cp": self.cp, "teamSize": self.team_size, "pick": self.pick, "uniqueDex": self.unique_dex,
                "notes": self.notes}


PP_NOTES = ("Play! Pokémon (manual de torneos rev. 1-sep-2026): equipo de 3 a 6 Pokémon fijo durante el torneo, "
            "se eligen 3 en cada juego, listas de equipo (especie, PC y ataques) visibles para el rival, "
            "sin dos Pokémon con el mismo número de Pokédex, sin Pokémon megaevolucionados salvo formato "
            "limitado anunciado, Liga Super Ball, mejor de 3 (finales mejor de 5). Consulte además la "
            "Banned Pokémon List oficial vigente: este programa no la descarga.")

BASE_FORMATS: dict[str, Format] = {
    "gbl-great": Format("gbl-great", "GO Battle League - Liga Super Ball", "all", "all", 1500, 3),
    "gbl-ultra": Format("gbl-ultra", "GO Battle League - Liga Ultra Ball", "all", "all", 2500, 3),
    "gbl-master": Format("gbl-master", "GO Battle League - Liga Master Ball", "all", "all", 10000, 3),
    "pp-championship": Format("pp-championship", "Play! Pokémon Championship Series (Liga Super Ball)",
                              "championshipseries", "all", 1500, 6, 3, True, PP_NOTES),
    "pp-laic2027": Format("pp-laic2027", "Play! Pokémon LAIC 2027 (copa limitada según PvPoke)",
                          "laic2027", "laic2027", 1500, 6, 3, True,
                          PP_NOTES + " Las reglas de esta copa se toman de la definición de PvPoke; "
                          "verifíquelas en laic.gg."),
}


def resolve_format(gm: GameMaster, key: str) -> Format:
    """Acepta una clave de BASE_FORMATS o 'copa:pc' de cualquier copa del gamemaster (formato GBL de 3)."""
    if key in BASE_FORMATS:
        return BASE_FORMATS[key]
    if ":" in key:
        cup, cp = key.split(":", 1)
        if cup in gm.cups:
            c = gm.cups[cup]
            return Format(key, c.get("title", cup), cup, c.get("rankingAlias", cup), int(cp), 3)
    raise ValueError(f"Formato desconocido: {key}. Use list_formats para ver opciones.")


def list_formats(gm: GameMaster) -> list[dict[str, Any]]:
    out = [f.to_dict() for f in BASE_FORMATS.values()]
    seen = {(f.cup, f.cp) for f in BASE_FORMATS.values()}
    for f in gm.formats:
        if f.get("cup") == "custom" or (f["cup"], int(f["cp"])) in seen:
            continue
        out.append({"key": f"{f['cup']}:{f['cp']}", "title": f["title"], "cup": f["cup"], "cp": int(f["cp"]),
                    "teamSize": 3, "rules": f.get("rules", []), "rankingsPublic": not f.get("hideRankings", False)})
    return out


@dataclass
class MetaEntry:
    rank: int
    build: Build
    score: float
    scores: list[float]
    raw: dict[str, Any] = field(repr=False, default_factory=dict)


class Meta:
    """Ranking de PvPoke de un formato convertido en Builds simulables."""

    def __init__(self, gm: GameMaster, fmt: Format, category: str = "overall"):
        self.gm, self.fmt, self.category = gm, fmt, category
        self.rows = data.rankings(fmt.rankings_cup, fmt.cp, category)
        self.by_id = {r["speciesId"]: r for r in self.rows}

    def entries(self, n: int, legal_only: bool = True) -> list[MetaEntry]:
        out: list[MetaEntry] = []
        for i, r in enumerate(self.rows):
            sp = self.gm.species.get(r["speciesId"])
            if sp is None:
                continue
            if legal_only and self.fmt.cup != self.fmt.rankings_cup and not self.gm.cup_allows(sp, self.fmt.cup, self.fmt.cp)[0]:
                continue
            try:
                b = make_build(self.gm, sp, self.fmt.cp, ranking_moveset=r.get("moveset"))
            except ValueError:
                continue
            out.append(MetaEntry(rank=i + 1, build=b, score=float(r.get("score", 0)), scores=r.get("scores", []), raw=r))
            if len(out) >= n:
                break
        return out

    def build_for(self, sp: Species, fast: str | None = None, charged: list[str] | None = None,
                  ivs: tuple[int, int, int] | None = None, level: float | None = None) -> Build:
        r = self.by_id.get(sp.species_id)
        return make_build(self.gm, sp, self.fmt.cp, fast=fast, charged=charged, ivs=ivs, level=level,
                          ranking_moveset=r.get("moveset") if r else None)


@lru_cache(maxsize=64)
def get_meta(gm: GameMaster, fmt: Format, category: str = "overall") -> Meta:
    return Meta(gm, fmt, category)


# --- Métricas -------------------------------------------------------------------

def avg_rating(a: Build, b: Build, scenarios: tuple[str, ...] = DEFAULT_SCENARIOS) -> int:
    return round(sum(rating(a, b, SCENARIOS[s]) for s in scenarios) / len(scenarios))


def type_profile(members: list[Build]) -> dict[str, Any]:
    """Multiplicador defensivo de cada miembro frente a cada tipo atacante."""
    table = {t: [round(effectiveness(t, m.species.types), 3) for m in members] for t in TYPES}
    shared_weak = [t for t, v in table.items() if sum(x > 1 for x in v) >= 2 and not any(x < 1 for x in v)]
    unresisted = [t for t, v in table.items() if not any(x < 1 for x in v)]
    offense = sorted({m.type for b in members for m in (b.fast, *b.charged)})
    no_se_coverage = [t for t in TYPES if not any(effectiveness(mt, [t]) > 1 for mt in offense)]
    return {"defensive": table, "sharedWeaknesses": shared_weak, "unresistedTypes": unresisted,
            "attackTypes": offense, "typesNotHitSuperEffectively": no_se_coverage}


def _matrix(members: list[Build], meta: list[MetaEntry], scenarios) -> list[list[int]]:
    return [[avg_rating(m, e.build, scenarios) for e in meta] for m in members]


def team_metrics(members: list[Build], meta: list[MetaEntry], scenarios=DEFAULT_SCENARIOS,
                 matrix: list[list[int]] | None = None) -> dict[str, float]:
    if not members:
        return {"coverage": 0.0, "robustCoverage": 0.0, "teamScore": 0.0}
    M = matrix if matrix is not None else _matrix(members, meta, scenarios)
    wsum = sum(e.score for e in meta) or 1
    cov = rob = ts = 0.0
    for j, e in enumerate(meta):
        col = [M[i][j] for i in range(len(members))]
        wins = sum(r > 500 for r in col)
        cov += e.score * (wins >= 1)
        rob += e.score * (wins >= 2)
        ts += e.score * max(col)
    return {"coverage": round(cov / wsum, 3), "robustCoverage": round(rob / wsum, 3), "teamScore": round(ts / wsum)}


def analyze_team(gm: GameMaster, fmt: Format, members: list[Build], n_meta: int = 50,
                 scenarios: tuple[str, ...] = DEFAULT_SCENARIOS) -> dict[str, Any]:
    meta_obj = get_meta(gm, fmt)
    meta = meta_obj.entries(n_meta)
    M = _matrix(members, meta, scenarios)
    metrics = team_metrics(members, meta, scenarios, M)
    per_member = []
    for i, m in enumerate(members):
        row = M[i]
        order = sorted(range(len(meta)), key=lambda j: row[j])
        per_member.append({
            "pokemon": m.to_dict(),
            "avgRating": round(sum(row) / len(row)),
            "winsVsMeta": sum(r > 500 for r in row),
            "bestMatchups": [{"opponent": meta[j].build.species.species_id, "rating": row[j]} for j in order[::-1][:5]],
            "worstMatchups": [{"opponent": meta[j].build.species.species_id, "rating": row[j]} for j in order[:5]],
            "pvpokeRank": meta_obj.by_id.get(m.species.species_id, {}).get("score"),
        })
    threats = []
    for j, e in enumerate(meta):
        col = [M[i][j] for i in range(len(members))]
        best = max(col)
        wins = sum(r > 500 for r in col)
        if wins <= 1:
            threats.append({"opponent": e.build.species.species_id, "name": e.build.species.name,
                            "metaRank": e.rank, "pvpokeScore": e.score, "bestAnswer":
                            members[col.index(best)].species.species_id, "bestRating": best,
                            "membersThatWin": wins, "severity": round(e.score * max(0, 600 - best) / 100, 1)})
    threats.sort(key=lambda t: -t["severity"])
    result: dict[str, Any] = {
        "format": fmt.to_dict(), "metaSize": len(meta), "scenarios": list(scenarios),
        "metrics": metrics, "members": per_member, "threats": threats[:12],
        "typeProfile": type_profile(members),
        "warnings": legality_warnings(gm, fmt, members),
    }
    if fmt.team_size > 3 and len(members) > 3:
        subsets = []
        for combo in itertools.combinations(range(len(members)), 3):
            sub = [M[i] for i in combo]
            met = team_metrics([members[i] for i in combo], meta, scenarios, sub)
            subsets.append({"members": [members[i].species.species_id for i in combo], **met})
        subsets.sort(key=lambda s: (-s["coverage"], -s["robustCoverage"], -s["teamScore"]))   # Play! Pokémon: cobertura
        result["bestTrios"] = subsets[:5]
    return result


def legality_warnings(gm: GameMaster, fmt: Format, members: list[Build]) -> list[str]:
    w = []
    for m in members:
        ok, msg = gm.cup_allows(m.species, fmt.cup, fmt.cp)
        if not ok:
            w.append(f"{m.species.name}: {msg} ({fmt.cup}).")
        if m.stats.cp > fmt.cp:
            w.append(f"{m.species.name}: PC {m.stats.cp} supera el tope {fmt.cp}.")
    if fmt.unique_dex:
        dex = [m.species.dex for m in members]
        dups = {d for d in dex if dex.count(d) > 1}
        if dups:
            w.append(f"Número de Pokédex repetido {sorted(dups)}: no permitido en Play! Pokémon.")
    if len(members) > fmt.team_size:
        w.append(f"El formato admite como máximo {fmt.team_size} Pokémon.")
    return w


def suggest_additions(gm: GameMaster, fmt: Format, members: list[Build], n_candidates: int = 80,
                      n_meta: int = 50, top: int = 5, scenarios=DEFAULT_SCENARIOS) -> dict[str, Any]:
    meta_obj = get_meta(gm, fmt)
    meta = meta_obj.entries(n_meta)
    cands = meta_obj.entries(n_candidates)
    base = team_metrics(members, meta, scenarios)
    have_ids = {m.species.species_id for m in members}
    have_dex = {m.species.dex for m in members}
    base_M = _matrix(members, meta, scenarios)
    out = []
    for c in cands:
        if c.build.species.species_id in have_ids:
            continue
        if fmt.unique_dex and c.build.species.dex in have_dex:
            continue
        if not gm.cup_allows(c.build.species, fmt.cup, fmt.cp)[0]:
            continue
        row = [avg_rating(c.build, e.build, scenarios) for e in meta]
        met = team_metrics(members + [c.build], meta, scenarios, base_M + [row])
        out.append({"pokemon": c.build.to_dict(), "metaRank": c.rank, **met,
                    "deltaCoverage": round(met["coverage"] - base["coverage"], 3),
                    "deltaTeamScore": met["teamScore"] - base["teamScore"]})
    if fmt.team_size == 3:
        out.sort(key=lambda x: (-x["teamScore"], -x["coverage"]))      # GBL: puntuación
    else:
        out.sort(key=lambda x: (-x["coverage"], -x["robustCoverage"], -x["teamScore"]))   # Play! Pokémon: cobertura
    return {"format": fmt.key, "current": base, "suggestions": out[:top], "candidatesEvaluated": len(out),
            "metaSize": len(meta)}


def counters(gm: GameMaster, fmt: Format, target: Build, n_candidates: int = 120, top: int = 10,
             scenarios=DEFAULT_SCENARIOS) -> list[dict[str, Any]]:
    cands = get_meta(gm, fmt).entries(n_candidates)
    res = []
    for c in cands:
        if c.build.species.species_id == target.species.species_id:
            continue
        rs = {s: rating(c.build, target, SCENARIOS[s]) for s in scenarios}
        res.append({"pokemon": c.build.to_dict(), "metaRank": c.rank, "ratings": rs,
                    "avg": round(sum(rs.values()) / len(rs))})
    res.sort(key=lambda x: -x["avg"])
    return res[:top]


def team_preview_pick(gm: GameMaster, mine: list[Build], theirs: list[Build],
                      scenarios=DEFAULT_SCENARIOS) -> dict[str, Any]:
    """Play! Pokémon: con ambos equipos de 6 visibles, ¿qué 3 llevar?

    Heurística (no es teoría de juegos exacta del 3v3, que depende del orden y de los cambios):
    V(A,B) = (media_{j∈B} max_{i∈A} R_ij + media_{i∈A} min_{j∈B} R_ij) / 2, con R la matriz de
    ratings. Se informan el trío maximin (mejor peor caso frente a cualquier trío rival) y el
    de mejor media.
    """
    R = [[avg_rating(a, b, scenarios) for b in theirs] for a in mine]
    my_trios = list(itertools.combinations(range(len(mine)), min(3, len(mine))))
    their_trios = list(itertools.combinations(range(len(theirs)), min(3, len(theirs))))

    def V(A, B):
        answer = sum(max(R[i][j] for i in A) for j in B) / len(B)
        exposure = sum(min(R[i][j] for j in B) for i in A) / len(A)
        return (answer + exposure) / 2

    rows = []
    for A in my_trios:
        vals = [V(A, B) for B in their_trios]
        worst_i = min(range(len(vals)), key=lambda k: vals[k])
        rows.append({"trio": [mine[i].species.species_id for i in A], "worstCase": round(vals[worst_i]),
                     "worstAgainst": [theirs[j].species.species_id for j in their_trios[worst_i]],
                     "average": round(sum(vals) / len(vals))})
    maximin = max(rows, key=lambda r: (r["worstCase"], r["average"]))
    best_avg = max(rows, key=lambda r: (r["average"], r["worstCase"]))
    threats = []
    for j, b in enumerate(theirs):
        col = [R[i][j] for i in range(len(mine))]
        threats.append({"opponent": b.species.species_id, "myBestAnswer": mine[col.index(max(col))].species.species_id,
                        "bestRating": max(col), "myMembersThatWin": sum(r > 500 for r in col)})
    threats.sort(key=lambda t: t["bestRating"])
    return {"matrix": {"rows": [m.species.species_id for m in mine], "cols": [t.species.species_id for t in theirs],
                       "ratings": R},
            "recommendedMaximin": maximin, "recommendedAverage": best_avg,
            "allTrios": sorted(rows, key=lambda r: -r["worstCase"])[:8], "theirThreats": threats,
            "method": team_preview_pick.__doc__.strip()}
