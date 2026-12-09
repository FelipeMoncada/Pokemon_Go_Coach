"""Modelo de datos del juego (especies, movimientos, tipos, estadísticas) a partir del gamemaster de PvPoke.

Las constantes numéricas (CPM, multiplicadores de daño, tabla de tipos) se
replican de la implementación de PvPoke (``src/js/battle/DamageCalculator.js`` y
``src/js/pokemon/Pokemon.js``), que a su vez proviene del gamemaster del juego.
"""
from __future__ import annotations

import difflib
import math
import unicodedata
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from . import data

# --- Constantes de daño (PvPoke DamageCalculator.js) -------------------------
BONUS = 1.2999999523162841796875
SUPER_EFFECTIVE = 1.60000002384185791015625
RESISTED = 0.625
DOUBLE_RESISTED = 0.390625
STAB = 1.2000000476837158203125
SHADOW_ATK = 1.2
SHADOW_DEF = 0.83333331
BUFF_DIVISOR = 4
MAX_BUFF_STAGES = 4

# CP multipliers por nivel; índice = (nivel - 1) * 2, niveles 1 .. 55 en pasos de 0.5
CPMS = [0.0939999967813491, 0.135137430784308, 0.166397869586944, 0.192650914456886, 0.215732470154762, 0.236572655026622, 0.255720049142837, 0.273530381100769, 0.290249884128570, 0.306057381335773, 0.321087598800659, 0.335445032295077, 0.349212676286697, 0.362457748778790, 0.375235587358474, 0.387592411085168, 0.399567276239395, 0.411193549517250, 0.422500014305114, 0.432926413410414, 0.443107545375824, 0.453059953871985, 0.462798386812210, 0.472336077786704, 0.481684952974319, 0.490855810259008, 0.499858438968658, 0.508701756943992, 0.517393946647644, 0.525942508771329, 0.534354329109191, 0.542635762230353, 0.550792694091796, 0.558830599438087, 0.566754519939422, 0.574569148039264, 0.582278907299041, 0.589887911977272, 0.597400009632110, 0.604823657502073, 0.612157285213470, 0.619404110566050, 0.626567125320434, 0.633649181622743, 0.640652954578399, 0.647580963301656, 0.654435634613037, 0.661219263506722, 0.667934000492096, 0.674581899290818, 0.681164920330047, 0.687684905887771, 0.694143652915954, 0.700542893277978, 0.706884205341339, 0.713169102333341, 0.719399094581604, 0.725575616972598, 0.731700003147125, 0.734741011137376, 0.737769484519958, 0.740785574597326, 0.743789434432983, 0.746781208702482, 0.749761044979095, 0.752729105305821, 0.755685508251190, 0.758630366519684, 0.761563837528228, 0.764486065255226, 0.767397165298461, 0.770297273971590, 0.773186504840850, 0.776064945942412, 0.778932750225067, 0.781790064808426, 0.784636974334716, 0.787473583646825, 0.790300011634826, 0.792803950958807, 0.795300006866455, 0.797803921486970, 0.800300002098083, 0.802803892322847, 0.805299997329711, 0.807803863460723, 0.810299992561340, 0.812803834895026, 0.815299987792968, 0.817803806620319, 0.820299983024597, 0.822803778631297, 0.825299978256225, 0.827803750922782, 0.830299973487854, 0.832803753381377, 0.835300028324127, 0.837803755931569, 0.840300023555755, 0.842803729034748, 0.845300018787384, 0.847803702398935, 0.850300014019012, 0.852803676019539, 0.855300009250640, 0.857803649892077, 0.860300004482269, 0.862803624012168, 0.865299999713897]

TYPES = ["normal", "fighting", "flying", "poison", "ground", "rock", "bug", "ghost", "steel",
         "fire", "water", "grass", "electric", "psychic", "ice", "dragon", "dark", "fairy"]

# Tabla defensiva: tipo defensor -> (debilidades, resistencias, "inmunidades" = doble resistencia en GO)
_DEF_TRAITS: dict[str, tuple[list[str], list[str], list[str]]] = {
    "normal": (["fighting"], [], ["ghost"]),
    "fighting": (["flying", "psychic", "fairy"], ["rock", "bug", "dark"], []),
    "flying": (["rock", "electric", "ice"], ["fighting", "bug", "grass"], ["ground"]),
    "poison": (["ground", "psychic"], ["fighting", "poison", "bug", "fairy", "grass"], []),
    "ground": (["water", "grass", "ice"], ["poison", "rock"], ["electric"]),
    "rock": (["fighting", "ground", "steel", "water", "grass"], ["normal", "flying", "poison", "fire"], []),
    "bug": (["flying", "rock", "fire"], ["fighting", "ground", "grass"], []),
    "ghost": (["ghost", "dark"], ["poison", "bug"], ["normal", "fighting"]),
    "steel": (["fighting", "ground", "fire"],
              ["normal", "flying", "rock", "bug", "steel", "grass", "psychic", "ice", "dragon", "fairy"], ["poison"]),
    "fire": (["ground", "rock", "water"], ["bug", "steel", "fire", "grass", "ice", "fairy"], []),
    "water": (["grass", "electric"], ["steel", "fire", "water", "ice"], []),
    "grass": (["flying", "poison", "bug", "fire", "ice"], ["ground", "water", "grass", "electric"], []),
    "electric": (["ground"], ["flying", "steel", "electric"], []),
    "psychic": (["bug", "ghost", "dark"], ["fighting", "psychic"], []),
    "ice": (["fighting", "fire", "steel", "rock"], ["ice"], []),
    "dragon": (["dragon", "ice", "fairy"], ["fire", "water", "grass", "electric"], []),
    "dark": (["fighting", "fairy", "bug"], ["ghost", "dark"], ["psychic"]),
    "fairy": (["poison", "steel"], ["fighting", "bug", "dark"], ["dragon"]),
}


def effectiveness(move_type: str, target_types: list[str]) -> float:
    mult = 1.0
    for t in target_types:
        if t in (None, "none"):
            continue
        weak, res, imm = _DEF_TRAITS[t]
        if move_type in weak:
            mult *= SUPER_EFFECTIVE
        elif move_type in res:
            mult *= RESISTED
        elif move_type in imm:
            mult *= DOUBLE_RESISTED
    return mult


def cpm_for_level(level: float) -> float:
    idx = round((level - 1) * 2)
    if not 0 <= idx < len(CPMS):
        raise ValueError(f"Nivel fuera de rango: {level}")
    return CPMS[idx]


def calc_cp(base: dict[str, int], ivs: tuple[int, int, int], level: float) -> int:
    cpm = cpm_for_level(level)
    a, d, h = base["atk"] + ivs[0], base["def"] + ivs[1], base["hp"] + ivs[2]
    return max(10, math.floor(a * math.sqrt(d) * math.sqrt(h) * cpm * cpm / 10))


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return "".join(ch for ch in s if ch.isalnum())


@dataclass(frozen=True)
class Move:
    move_id: str
    name: str
    type: str
    power: float
    energy: int          # coste (cargados)
    energy_gain: int     # ganancia (rápidos)
    turns: int           # duración en turnos de 0,5 s (rápidos)
    buffs: tuple[int, int] | None = None
    buff_target: str | None = None
    buffs_self: tuple[int, int] | None = None
    buffs_opponent: tuple[int, int] | None = None
    buff_chance: float = 0.0
    archetype: str | None = None

    @property
    def is_fast(self) -> bool:
        return self.energy_gain > 0 or self.energy == 0

    @classmethod
    def from_json(cls, j: dict[str, Any]) -> "Move":
        def tup(v):
            return tuple(int(x) for x in v) if v else None
        return cls(
            move_id=j["moveId"], name=j.get("name", j["moveId"]), type=j["type"],
            power=float(j.get("power", 0)), energy=int(j.get("energy", 0)),
            energy_gain=int(j.get("energyGain", 0)), turns=int(j.get("turns", 1) or 1),
            buffs=tup(j.get("buffs")), buff_target=j.get("buffTarget"),
            buffs_self=tup(j.get("buffsSelf")), buffs_opponent=tup(j.get("buffsOpponent")),
            buff_chance=float(j.get("buffApplyChance", 0) or 0), archetype=j.get("archetype"),
        )

    def to_dict(self) -> dict[str, Any]:
        d = {"id": self.move_id, "name": self.name, "type": self.type, "power": self.power}
        if self.is_fast:
            d.update(energyGain=self.energy_gain, turns=self.turns)
        else:
            d.update(energy=self.energy)
            if self.buffs or self.buffs_self or self.buffs_opponent:
                d.update(buffs=self.buffs or [self.buffs_self, self.buffs_opponent],
                         buffTarget=self.buff_target, buffChance=self.buff_chance)
        return d


@dataclass
class Species:
    species_id: str
    name: str
    dex: int
    types: list[str]
    base: dict[str, int]
    fast_moves: list[str]
    charged_moves: list[str]
    elite_moves: list[str]
    tags: list[str]
    default_ivs: dict[str, list[float]]
    released: bool
    family: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def is_shadow(self) -> bool:
        return "shadow" in self.tags

    @property
    def is_mega(self) -> bool:
        return "mega" in self.tags

    @property
    def real_types(self) -> list[str]:
        return [t for t in self.types if t and t != "none"]

    @classmethod
    def from_json(cls, j: dict[str, Any]) -> "Species":
        return cls(
            species_id=j["speciesId"], name=j["speciesName"], dex=int(j["dex"]), types=list(j["types"]),
            base=dict(j["baseStats"]), fast_moves=list(j.get("fastMoves", [])),
            charged_moves=list(j.get("chargedMoves", [])) + list(j.get("extraChargedMoves", []) or []),
            elite_moves=list(j.get("eliteMoves", []) or []), tags=list(j.get("tags", []) or []),
            default_ivs=dict(j.get("defaultIVs", {}) or {}), released=bool(j.get("released", True)),
            family=dict(j.get("family", {}) or {}), raw=j,
        )


@dataclass(frozen=True)
class Stats:
    level: float
    ivs: tuple[int, int, int]
    cp: int
    atk: float
    defense: float
    hp: int

    def to_dict(self) -> dict[str, Any]:
        return {"level": self.level, "ivs": list(self.ivs), "cp": self.cp,
                "atk": round(self.atk, 2), "def": round(self.defense, 2), "hp": self.hp,
                "statProduct": round(self.atk * self.defense * self.hp / 1000, 1)}


def compute_stats(sp: Species, cp_cap: int, ivs: tuple[int, int, int] | None = None,
                  level: float | None = None, max_level: float = 50) -> Stats:
    """Estadísticas de combate.

    - Si se dan ``ivs`` y ``level`` se usan tal cual.
    - Si se dan sólo ``ivs`` se busca el nivel más alto (<= ``max_level``) bajo el tope de PC.
    - Si no, se usan los IVs por defecto de PvPoke para la liga (``defaultIVs``), y en su
      defecto 15/15/15 al nivel más alto permitido.
    """
    if ivs is None:
        key = f"cp{cp_cap}"
        dv = sp.default_ivs.get(key)
        if dv and level is None:
            level, ivs = float(dv[0]), (int(dv[1]), int(dv[2]), int(dv[3]))
        else:
            ivs = (15, 15, 15)
    if level is None:
        level = 1.0
        lv = 1.0
        while lv <= max_level:
            if calc_cp(sp.base, ivs, lv) <= cp_cap:
                level = lv
            else:
                break
            lv += 0.5
    cpm = cpm_for_level(level)
    atk = cpm * (sp.base["atk"] + ivs[0])
    df = cpm * (sp.base["def"] + ivs[1])
    hp = max(10, math.floor(cpm * (sp.base["hp"] + ivs[2])))
    return Stats(level=level, ivs=ivs, cp=calc_cp(sp.base, ivs, level), atk=atk, defense=df, hp=hp)


class GameMaster:
    def __init__(self, raw: dict[str, Any] | None = None):
        self.raw = raw if raw is not None else data.gamemaster()
        self.timestamp = self.raw.get("timestamp")
        self.species: dict[str, Species] = {}
        for p in self.raw["pokemon"]:
            sp = Species.from_json(p)
            self.species[sp.species_id] = sp
        self.moves: dict[str, Move] = {m["moveId"]: Move.from_json(m) for m in self.raw["moves"]}
        self.cups: dict[str, dict[str, Any]] = {c["name"]: c for c in self.raw.get("cups", [])}
        self.formats: list[dict[str, Any]] = list(self.raw.get("formats", []))
        self.gl_ineligible: set[str] = set(self.raw.get("greatLeagueIneligible", []))

    # --- Búsqueda de nombres ------------------------------------------------
    @cached_property
    def _species_index(self) -> dict[str, str]:
        idx: dict[str, str] = {}
        for sid, sp in self.species.items():
            idx.setdefault(_norm(sid), sid)
            idx.setdefault(_norm(sp.name), sid)
            for nick in sp.raw.get("nicknames", []) or []:
                idx.setdefault(_norm(nick), sid)
        return idx

    _ES_ALIASES = {
        "oscuro": "shadow", "oscura": "shadow", "sombra": "shadow", "galar": "galarian",
        "alola": "alolan", "hisui": "hisuian", "paldea": "paldean", "megaevolucion": "mega",
    }

    def find_species(self, query: str, fuzzy: bool = True) -> Species | None:
        """Resuelve un nombre o id (tolerante a mayúsculas, acentos y alias en español).

        Con ``fuzzy=False`` solo acepta coincidencias exactas (tras normalizar y reordenar
        modificadores como "oscuro" o "de Galar"); lo usa el intérprete de texto libre para
        no confundir palabras comunes con Pokémon.
        """
        q = query.strip()
        if q in self.species:
            return self.species[q]
        n = _norm(q)
        if n in self._species_index:
            return self.species[self._species_index[n]]
        # Reordenar "galarian stunfisk" -> "stunfiskgalarian", "shadow x" -> "xshadow"
        words = [_norm(w) for w in q.replace("(", " ").replace(")", " ").replace("_", " ").split()]
        words = [self._ES_ALIASES.get(w, w) for w in words if w and w not in ("de", "del")]
        modifiers = [w for w in words if w in ("shadow", "galarian", "alolan", "hisuian", "paldean", "mega")]
        base = [w for w in words if w not in modifiers]
        if base:
            order = {"mega": 0, "galarian": 1, "alolan": 1, "hisuian": 1, "paldean": 1, "shadow": 2}
            cand = "".join(base) + "".join(sorted(modifiers, key=lambda m: order[m]))
            if cand in self._species_index:
                return self.species[self._species_index[cand]]
        if not fuzzy:
            return None
        close = difflib.get_close_matches(n, self._species_index.keys(), n=1, cutoff=0.85)
        return self.species[self._species_index[close[0]]] if close else None

    def forms_of(self, query: str) -> list[Species]:
        """Formas cuyo id empieza por el nombre dado (p. ej. 'Giratina' -> altered, origin),
        sin variantes oscuras ni mega. Sirve cuando el nombre base no existe como especie."""
        n = _norm(query)
        if not n:
            return []
        return [sp for sid, sp in self.species.items()
                if _norm(sid.split("_")[0]) == n and "_" in sid and not sp.is_shadow and not sp.is_mega]

    def suggest_species(self, query: str, n: int = 5) -> list[str]:
        close = difflib.get_close_matches(_norm(query), self._species_index.keys(), n=n * 3, cutoff=0.5)
        out = []
        for c in close:
            sid = self._species_index[c]
            if sid not in out:
                out.append(sid)
        return out[:n]

    def find_move(self, query: str) -> Move | None:
        q = query.strip()
        if q.upper() in self.moves:
            return self.moves[q.upper()]
        n = _norm(q)
        for m in self.moves.values():
            if _norm(m.move_id) == n or _norm(m.name) == n:
                return m
        close = difflib.get_close_matches(n, [_norm(m.name) for m in self.moves.values()], n=1, cutoff=0.85)
        if close:
            for m in self.moves.values():
                if _norm(m.name) == close[0]:
                    return m
        return None

    # --- Legalidad en copas -------------------------------------------------
    def cup_allows(self, sp: Species, cup_name: str, cp: int) -> tuple[bool, str]:
        """Replica la lógica de filtros de PvPoke (GameMaster.generateFilteredPokemonList).

        No aplica el umbral de "stat product" mínimo que PvPoke usa para recortar
        sus rankings (eso no es una regla del juego). Filtros no soportados se
        informan en el mensaje.
        """
        cup = self.cups.get(cup_name)
        if cup is None:
            return False, f"Copa desconocida: {cup_name}"
        if not sp.released:
            return False, "No liberado en el juego según el gamemaster de PvPoke."
        if cp < 2500 and sp.species_id in self.gl_ineligible:
            return False, "No elegible en Liga Super Ball (no puede bajar de 1500 PC)."
        allowed = False
        include_id = False
        notes: list[str] = []
        for is_include, filters in ((True, cup.get("include", [])), (False, cup.get("exclude", []))):
            matched = 0
            required = len(filters)
            for f in filters:
                if f.get("leagues") and cp not in f["leagues"]:
                    required -= 1
                    continue
                ft, vals = f.get("filterType"), f.get("values", [])
                if ft == "type":
                    if any(t in vals for t in sp.types):
                        matched += 1
                elif ft == "dex":
                    for k in range(0, len(vals) - 1, 2):
                        if vals[k] <= sp.dex <= vals[k + 1]:
                            matched += 1
                            break
                elif ft == "tag":
                    matched += sum(1 for v in vals if v in sp.tags)
                elif ft == "id":
                    if is_include and len(filters) > 1:
                        required -= 1
                    test = sp.species_id
                    if (not is_include) or f.get("includeShadows"):
                        test = test.replace("_shadow", "").replace("_xs", "")
                    if test in vals or sp.species_id in vals:
                        matched += len(filters)
                        if is_include:
                            include_id = True
                elif ft == "move":
                    known = set(sp.fast_moves) | set(sp.charged_moves)
                    matched += sum(1 for v in vals if v in known)
                elif ft == "moveType":
                    known_types = {self.moves[m].type for m in sp.fast_moves + sp.charged_moves if m in self.moves}
                    matched += sum(1 for v in vals if v in known_types)
                else:
                    notes.append(f"filtro '{ft}' no verificado")
            if is_include and matched >= required:
                allowed = True
            if (not is_include) and matched > 0 and not include_id:
                allowed = False
        msg = "Permitido" if allowed else "Excluido por las reglas de la copa"
        if notes:
            msg += " (" + "; ".join(notes) + ")"
        return allowed, msg
