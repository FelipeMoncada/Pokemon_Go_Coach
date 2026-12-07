"""Simulador determinista de combates 1v1 de Pokémon GO PvP.

Modelo (deliberadamente simple y documentado; NO es una réplica del motor de PvPoke):

* Turnos de 0,5 s. Un ataque rápido de ``n`` turnos ocupa ``n`` turnos y su daño y
  energía se aplican al final del último.
* Los ataques cargados se resuelven al inicio del turno en que se deciden, antes de
  que terminen los ataques rápidos de ese turno. Si ambos lanzan a la vez, va primero
  el de mayor Ataque (CMP). En empate exacto el juego decide al azar: ``simulate`` usa
  ``cmp_tie`` (0 o 1) y ``rating`` promedia ambos resultados.
* Fórmula de daño, STAB, efectividad, multiplicadores de sombra y de buffs: idénticos
  a PvPoke (``DamageCalculator.js``).
* Buffs/debuffs se aplican sólo si su probabilidad es 1 (p. ej. Power-Up Punch,
  Superpower). Los de probabilidad < 1 se ignoran.
* Disfraz de Mimikyu: el primer cargado no escudado hace 1 de daño y aplica -1 Defensa
  (como PvPoke). No se modelan otros cambios de forma (Aegislash, Morpeko, Minior),
  bonificación de ataques mega, retardos de animación, ni cambios de Pokémon.
* Política de escudos: ``pvpoke`` (por defecto; aproximación de ``ActionLogic.wouldShield``
  de PvPoke sin su componente aleatorio), ``always`` (escuda todo cargado mientras queden
  escudos) o ``smart`` (escuda si el ataque lo debilitaría o quita >= 40 % de su PS actual).
* Política de cargados: si el rival tiene escudos, lanza el más barato (cebo); si
  no, lanza el que debilita al rival o espera al de mejor daño por energía salvo que
  corra peligro de ser debilitado antes de poder lanzarlo.

Puntuación ("battle rating") con la misma definición que PvPoke:
``floor(500 * daño_infligido/PS_rival + 500 * PS_restantes/PS_propios)``; > 500 = victoria.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from .gamemaster import (BONUS, BUFF_DIVISOR, MAX_BUFF_STAGES, SHADOW_ATK, SHADOW_DEF, STAB,
                         GameMaster, Move, Species, Stats, compute_stats, effectiveness)

MAX_TURNS = 480  # 240 s de combate
SCENARIOS = {"0-0": (0, 0), "1-1": (1, 1), "2-2": (2, 2)}


@dataclass(frozen=True)
class Build:
    """Un Pokémon concreto: especie, estadísticas y set de movimientos."""
    species: Species
    stats: Stats
    fast: Move
    charged: tuple[Move, ...]

    @property
    def key(self) -> tuple:
        return (self.species.species_id, self.stats.level, self.stats.ivs,
                self.fast.move_id, tuple(m.move_id for m in self.charged))

    @property
    def label(self) -> str:
        cm = "/".join(m.name for m in self.charged)
        return f"{self.species.name} ({self.fast.name} | {cm})"

    def to_dict(self) -> dict[str, Any]:
        return {"speciesId": self.species.species_id, "name": self.species.name,
                "types": self.species.real_types, "fastMove": self.fast.move_id,
                "chargedMoves": [m.move_id for m in self.charged], "stats": self.stats.to_dict()}

    def __hash__(self) -> int:
        return hash(self.key)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Build) and self.key == other.key


def auto_moveset(gm: GameMaster, sp: Species) -> tuple[Move, tuple[Move, ...]]:
    """Set por defecto cuando no hay ranking: rápido con mejor (daño+energía) por turno con
    STAB, y dos cargados de mayor daño por energía preferentemente de tipos distintos."""
    def stab(m: Move) -> float:
        return STAB if m.type in sp.types else 1.0
    fasts = [gm.moves[m] for m in sp.fast_moves if m in gm.moves]
    chs = [gm.moves[m] for m in sp.charged_moves if m in gm.moves]
    if not fasts or not chs:
        raise ValueError(f"{sp.species_id} no tiene movimientos válidos en el gamemaster")
    fast = max(fasts, key=lambda m: (m.power * stab(m) + m.energy_gain) / m.turns)
    chs.sort(key=lambda m: m.power * stab(m) / max(m.energy, 1), reverse=True)
    first = chs[0]
    second = next((m for m in chs[1:] if m.type != first.type), chs[1] if len(chs) > 1 else None)
    return fast, (first,) + ((second,) if second else ())


def make_build(gm: GameMaster, sp: Species, cp_cap: int, fast: str | None = None,
               charged: list[str] | None = None, ivs: tuple[int, int, int] | None = None,
               level: float | None = None, ranking_moveset: list[str] | None = None) -> Build:
    if fast is None and not charged and ranking_moveset:
        ms = [m for m in ranking_moveset if m and m.lower() != "none"]
        fast, charged = ms[0], ms[1:]
    if charged:
        charged = [c for c in charged if c and c.lower() != "none"]
    if fast is None or not charged:
        af, ac = auto_moveset(gm, sp)
        fast = fast or af.move_id
        charged = charged or [m.move_id for m in ac]
    for mid in [fast, *charged]:
        if mid not in gm.moves:
            raise ValueError(f"Movimiento desconocido: {mid}")
    return Build(species=sp, stats=compute_stats(sp, cp_cap, ivs=ivs, level=level),
                 fast=gm.moves[fast], charged=tuple(gm.moves[c] for c in charged[:2]))


def _buff_mult(stage: int) -> float:
    if stage > 0:
        return (BUFF_DIVISOR + stage) / BUFF_DIVISOR
    return BUFF_DIVISOR / (BUFF_DIVISOR - stage)


@dataclass
class _Fighter:
    b: Build
    shields: int
    hp: int = 0
    energy: int = 0
    buffs: list[int] = field(default_factory=lambda: [0, 0])
    cooldown: int = 0           # turnos restantes del ataque rápido en curso
    fast_pending: bool = False
    charged_used: int = 0
    shields_used: int = 0
    disguise: bool = False

    def __post_init__(self):
        self.hp = self.b.stats.hp
        fc = self.b.species.raw.get("formChange") or {}
        self.disguise = fc.get("effect") == "protect"

    @property
    def atk(self) -> float:
        return self.b.stats.atk * (SHADOW_ATK if self.b.species.is_shadow else 1) * _buff_mult(self.buffs[0])

    @property
    def df(self) -> float:
        return self.b.stats.defense * (SHADOW_DEF if self.b.species.is_shadow else 1) * _buff_mult(self.buffs[1])


def damage(att: _Fighter, dfn: _Fighter, move: Move) -> int:
    stab = STAB if move.type in att.b.species.types else 1.0
    eff = effectiveness(move.type, dfn.b.species.types)
    return math.floor(move.power * stab * (att.atk / dfn.df) * eff * 0.5 * BONUS) + 1


def _apply_buffs(user: _Fighter, target: _Fighter, move: Move) -> None:
    if move.buff_chance < 1:
        return
    def add(f: _Fighter, delta):
        if not delta:
            return
        for i in (0, 1):
            f.buffs[i] = max(-MAX_BUFF_STAGES, min(MAX_BUFF_STAGES, f.buffs[i] + int(delta[i])))
    if move.buffs_self or move.buffs_opponent:
        add(user, move.buffs_self)
        add(target, move.buffs_opponent)
    elif move.buffs:
        add(user if move.buff_target == "self" else target, move.buffs)


def _choose_charged(me: _Fighter, opp: _Fighter, shield_policy: str = "pvpoke") -> Move | None:
    avail = [m for m in me.b.charged if me.energy >= m.energy]
    if not avail:
        return None
    dmg = {m.move_id: damage(me, opp, m) for m in me.b.charged}
    cheapest = min(avail, key=lambda m: (m.energy, -dmg[m.move_id]))

    # Peligro: ¿me debilitan antes de mi próxima decisión?
    opp_fast = damage(opp, me, opp.b.fast)
    window = me.b.fast.turns
    incoming = 0
    if opp.fast_pending and opp.cooldown <= window:
        incoming += opp_fast
        rest = window - opp.cooldown
        incoming += (rest // opp.b.fast.turns) * opp_fast
    else:
        incoming += (window // opp.b.fast.turns) * opp_fast
    opp_ready = [m for m in opp.b.charged if opp.energy >= m.energy]
    threat_ch = max((damage(opp, me, m) for m in opp_ready), default=0)
    in_danger = incoming >= me.hp or (me.shields == 0 and threat_ch >= me.hp)

    def would_shield(m: Move) -> bool:
        return _should_shield(me, opp, m, dmg[m.move_id], shield_policy, att_energy=me.energy - m.energy)

    if opp.shields > 0 and would_shield(cheapest):
        return cheapest  # cebo: el rival gastaría un escudo
    if opp.disguise:
        return cheapest  # romper el disfraz cuanto antes (como PvPoke)
    kos = [m for m in avail if dmg[m.move_id] >= opp.hp and not (opp.shields > 0 and would_shield(m))]
    if kos:
        return min(kos, key=lambda m: m.energy)
    best_avail = max(avail, key=lambda m: dmg[m.move_id])
    if in_danger or me.energy >= 100:
        return best_avail
    target = max(me.b.charged, key=lambda m: (dmg[m.move_id] / max(m.energy, 1), dmg[m.move_id]))
    if target in avail:
        return target
    return None


def _should_shield(att: _Fighter, dfn: _Fighter, move: Move, dmg: int, policy: str,
                   att_energy: int | None = None) -> bool:
    if dfn.shields <= 0:
        return False
    if policy == "always":
        return True
    if policy == "smart":
        return dmg >= dfn.hp or dmg >= 0.4 * dfn.hp
    # "pvpoke": aproximación determinista de ActionLogic.wouldShield
    post_hp = dfn.hp - dmg
    fast_dmg = damage(att, dfn, att.b.fast)
    energy = att.energy if att_energy is None else att_energy
    fast_attacks = math.ceil((move.energy - max(energy, 0)) / max(att.b.fast.energy_gain, 1)) + 1
    cycle = (fast_attacks * fast_dmg + 1) * dfn.shields
    if post_hp <= cycle:
        return True
    fast_dpt = fast_dmg / att.b.fast.turns
    for m in att.b.charged:
        cd = damage(att, dfn, m)
        if (cd >= dfn.hp / 1.4 and fast_dpt > 1.5) or cd >= dfn.hp - cycle:
            return True
    if move.buffs_self is None and move.buff_target == "self" and move.buffs and move.buffs[0] < 0 \
            and move.buff_chance >= 1 and dmg / dfn.hp > 0.55:
        return True
    return False


@dataclass
class BattleResult:
    ratings: tuple[int, int]
    hp_left: tuple[int, int]
    turns: int
    winner: int | None
    log: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {"ratings": list(self.ratings), "hpLeft": list(self.hp_left), "turns": self.turns,
                "winner": self.winner, "log": self.log}


def simulate(a: Build, b: Build, shields: tuple[int, int] = (1, 1), shield_policy: str = "pvpoke",
             with_log: bool = False, cmp_tie: int = 0) -> BattleResult:
    f = [_Fighter(a, shields[0]), _Fighter(b, shields[1])]
    log: list[str] = []
    turn = 0
    for turn in range(1, MAX_TURNS + 1):
        if f[0].hp <= 0 or f[1].hp <= 0:
            break
        # 1) decisiones de quienes están libres
        decided: list[tuple[int, Move]] = []
        for i in (0, 1):
            me, opp = f[i], f[1 - i]
            if me.cooldown == 0:
                ch = _choose_charged(me, opp, shield_policy)
                if ch is not None:
                    decided.append((i, ch))
                else:
                    me.cooldown = me.b.fast.turns
                    me.fast_pending = True
        # 2) cargados (CMP por ataque base, como PvPoke)
        decided.sort(key=lambda x: (-f[x[0]].b.stats.atk, x[0] != cmp_tie))
        for i, mv in decided:
            me, opp = f[i], f[1 - i]
            if me.hp <= 0 or opp.hp <= 0:
                continue
            me.energy -= mv.energy
            me.charged_used += 1
            dmg = damage(me, opp, mv)
            if _should_shield(me, opp, mv, dmg, shield_policy):
                opp.shields -= 1
                opp.shields_used += 1
                dmg = 1
                if with_log:
                    log.append(f"T{turn}: {me.b.species.name} usa {mv.name} -> escudado")
            elif opp.disguise:
                opp.disguise = False
                dmg = 1
                opp.buffs[1] = max(-MAX_BUFF_STAGES, opp.buffs[1] - 1)
                if with_log:
                    log.append(f"T{turn}: {me.b.species.name} usa {mv.name} -> rompe el disfraz")
            else:
                if with_log:
                    log.append(f"T{turn}: {me.b.species.name} usa {mv.name} -> {dmg} de daño")
            opp.hp -= dmg
            _apply_buffs(me, opp, mv)
        # 3) ataques rápidos que terminan en este turno
        landing = []
        for i in (0, 1):
            me = f[i]
            if me.fast_pending and me.hp > 0:
                me.cooldown -= 1
                if me.cooldown == 0:
                    landing.append(i)
        for i in landing:  # simultáneos: ambos aterrizan aunque uno caiga
            me, opp = f[i], f[1 - i]
            me.fast_pending = False
            opp.hp -= damage(me, opp, me.b.fast)
            me.energy = min(100, me.energy + me.b.fast.energy_gain)
    hp = [max(0, x.hp) for x in f]
    ratings = []
    for i in (0, 1):
        me, opp = f[i], f[1 - i]
        r = math.floor(500 * (opp.b.stats.hp - hp[1 - i]) / opp.b.stats.hp + 500 * hp[i] / me.b.stats.hp)
        ratings.append(r)
    winner = 0 if ratings[0] > ratings[1] else 1 if ratings[1] > ratings[0] else None
    return BattleResult(ratings=(ratings[0], ratings[1]), hp_left=(hp[0], hp[1]), turns=turn,
                        winner=winner, log=log)


@lru_cache(maxsize=200_000)
def rating(a: Build, b: Build, shields: tuple[int, int] = (1, 1), shield_policy: str = "pvpoke") -> int:
    """Rating de ``a`` contra ``b``; si hay empate de CMP posible, promedia ambos órdenes."""
    r0 = simulate(a, b, shields, shield_policy, cmp_tie=0).ratings[0]
    if a.stats.atk != b.stats.atk:
        return r0
    r1 = simulate(a, b, shields, shield_policy, cmp_tie=1).ratings[0]
    return round((r0 + r1) / 2)


def rating_scenarios(a: Build, b: Build, scenarios: tuple[str, ...] = ("0-0", "1-1", "2-2")) -> dict[str, int]:
    out = {s: rating(a, b, SCENARIOS[s]) for s in scenarios}
    out["avg"] = round(sum(out[s] for s in scenarios) / len(scenarios))
    return out
