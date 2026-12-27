"""Intérprete de preguntas en español SIN modelo de lenguaje (modo gratis).

Reconoce, con reglas explícitas y verificables:
  * Pokémon mencionados (nombres exactos tras normalizar; con alias "oscuro", "de Galar"…;
    tolerancia a erratas solo en listas separadas por comas),
  * el formato (Super/Ultra/Master Ball, Play! Pokémon, LAIC, copas de PvPoke),
  * la intención (ranking, ficha, combate, counters, análisis, sugerencia, team preview),
  * escudos y tamaño del top.
Devuelve siempre qué entendió, para que el usuario pueda corregirlo.
"""
from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any

from .commands import render
from .tools import Toolbox

# Palabras españolas que coinciden con nombres de Pokémon y no deben leerse como tales
_STOP_SINGLE = {"abra", "mew", "natu", "onix", "seel"}  # solo se aceptan si van en una lista separada por comas
_SEP_PREVIEW = ("|", "rival", "contra su", "del rival", "su equipo", "oponente", "enemigo")
_MODS = {"oscuro", "oscura", "shadow", "sombra", "galar", "galarian", "alola", "alolan", "hisui", "hisuian",
         "paldea", "paldean", "mega", "purificado", "purified"}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return s


def _has(text: str, *words: str) -> bool:
    return any(re.search(r"(?<![a-z])" + re.escape(w), text) for w in words)


@dataclass
class Parsed:
    intent: str
    fmt: str
    fmt_explicit: bool
    pokemon: list[str] = field(default_factory=list)          # speciesIds en orden de aparición
    positions: list[int] = field(default_factory=list)        # posición en el texto de cada Pokémon
    unknown: list[str] = field(default_factory=list)          # segmentos que parecían nombres y no se resolvieron
    corrections: list[str] = field(default_factory=list)      # erratas corregidas por similitud
    shields: int | None = None
    n: int | None = None
    category: str = "overall"
    split_at: int | None = None                               # posición del separador "mi equipo | rival"


def detect_format(gm_formats: list[dict[str, Any]], t: str) -> tuple[str, bool]:
    if _has(t, "laic"):
        return "pp-laic2027", True
    if _has(t, "play pokemon", "play! pokemon", "playpokemon", "torneo", "campeonato", "championship",
            "regional", "internacional", "mundial", "presencial"):
        return "pp-championship", True
    for f in gm_formats:
        key = f["key"]
        if ":" in key:
            cup = key.split(":")[0]
            if cup not in ("all", "mega") and _has(t, cup) and len(cup) >= 4:
                return key, True
    if _has(t, "mega"):
        cp = "2500" if _has(t, "ultra") else "10000" if _has(t, "master") else "1500"
        if _has(t, "liga mega", "mega liga", "mega great", "mega ultra", "mega master", "megas"):
            return f"mega:{cp}", True
    if _has(t, "ultra", "2500"):
        return "gbl-ultra", True
    if _has(t, "master", "maestra", "10000"):
        return "gbl-master", True
    if _has(t, "super ball", "superball", "liga super", "great", "1500", "super"):
        return "gbl-great", True
    return "gbl-great", False


def extract_pokemon(tb: Toolbox, text: str) -> tuple[list[str], list[int], list[str], list[str]]:
    """Busca Pokémon por n-gramas exactos y, dentro de listas con comas, con tolerancia a erratas."""
    gm = tb.gm
    found: list[tuple[int, str]] = []
    taken: set[int] = set()
    unknown_mods: list[str] = []
    tokens = [(m.start(), m.group()) for m in re.finditer(r"[A-Za-zÀ-ÿ0-9'’.\-]+", text)]
    in_list = "," in text or "|" in text
    i = 0
    while i < len(tokens):
        hit = None
        for L in (4, 3, 2, 1):
            if i + L > len(tokens):
                continue
            words = [w for _, w in tokens[i:i + L]]
            if L > 1 and _norm(words[-1]) in ("de", "del", "y"):
                continue
            phrase = " ".join(words)
            if L == 1 and (len(_norm(phrase)) < 3 or (_norm(phrase) in _STOP_SINGLE and not in_list)):
                continue
            sp = gm.find_species(phrase, fuzzy=False)
            if sp is not None:
                hit = (L, sp.species_id)
                break
            if L == 1:
                forms = gm.forms_of(phrase)
                if forms and _norm(phrase) not in _STOP_SINGLE:
                    hit = (1, phrase)   # nombre base con varias formas: lo resuelve Toolbox
                    break
        if hit:
            L, sid = hit
            # Modificador posterior que no formó una especie válida ("Medicham oscuro" no existe):
            # se informa en vez de usar en silencio la forma normal.
            j = i + L
            extra = []
            if j < len(tokens) and _norm(tokens[j][1]) in ("de", "del") and j + 1 < len(tokens) \
                    and _norm(tokens[j + 1][1]) in _MODS:
                extra = [tokens[j][1], tokens[j + 1][1]]
            elif j < len(tokens) and _norm(tokens[j][1]) in _MODS and _norm(tokens[j][1]) not in ("mega",):
                extra = [tokens[j][1]]
            if extra:
                phrase = " ".join(w for _, w in tokens[i:j]) + " " + " ".join(extra)
                unknown_mods.append(f"{phrase} (no existe esa forma en los datos de PvPoke)")
                i = j + len(extra)
                continue
            found.append((tokens[i][0], sid))
            taken.update(range(i, i + L))
            i += L
        else:
            i += 1
    unknown: list[str] = list(unknown_mods)
    corrections: list[str] = []
    if in_list:
        # Segmentos cortos de una lista que no se reconocieron exactamente: probar con erratas
        for m in re.finditer(r"[^,:;|\n]+", text):
            seg = m.group().strip()
            seg_clean = re.sub(r"^(y|e)\s+", "", seg, flags=re.I).strip(" .?!¿¡")
            if not seg_clean or len(seg_clean.split()) > 3:
                continue
            start = m.start() + m.group().find(seg_clean) if seg_clean in m.group() else m.start()
            if any(start <= pos < start + len(seg_clean) + 1 for pos, _ in found):
                continue
            if _norm(seg_clean).split()[0] in ("mi", "su", "tu", "el", "la", "que", "cual", "quien", "con"):
                continue
            sp = gm.find_species(seg_clean, fuzzy=True)
            if sp is not None:
                found.append((start, sp.species_id))
                corrections.append(f"{seg_clean} → {sp.species_id}")
            else:
                near = difflib.get_close_matches(_norm(seg_clean).replace(" ", ""),
                                                 list(gm._species_index.keys()), n=1, cutoff=0.7)
                if near:
                    unknown.append(f"{seg_clean} (¿{gm._species_index[near[0]]}?)")
    found.sort()
    return [s for _, s in found], [p for p, _ in found], unknown, corrections


def size_of(fmt: str) -> int:
    return 6 if fmt.startswith("pp-") else 3


def parse(tb: Toolbox, text: str) -> Parsed:
    t = _norm(text)
    fmt, explicit = detect_format(tb.list_formats()["formats"], t)
    mons, pos, unknown, corrections = extract_pokemon(tb, text)
    p = Parsed(intent="help", fmt=fmt, fmt_explicit=explicit, pokemon=mons, positions=pos, unknown=unknown,
               corrections=corrections)

    m = re.search(r"(\d)\s*escudo", t)
    if m:
        p.shields = int(m.group(1))
    elif _has(t, "sin escudo"):
        p.shields = 0
    m = re.search(r"top\s*(\d{1,3})|(\d{1,3})\s*mejores|(\d{1,2})\s*(?:trios|equipos|alternativas|opciones)", t)
    if m:
        p.n = int(m.group(1) or m.group(2) or m.group(3))
    elif _has(t, "todos los trios", "todas las combinaciones", "todos los equipos"):
        p.n = 20
    for words, cat in ((("lead", "abridor", "abrir", "inicio", "liderar"), "leads"),
                       (("closer", "cierre", "cerrar", "cerrador"), "closers"),
                       (("switch", "cambio", "pivote"), "switches"),
                       (("charger", "cargador"), "chargers"),
                       (("attacker", "atacante"), "attackers"),
                       (("consisten",), "consistency")):
        if _has(t, *words):
            p.category = cat
            break

    # separador entre mi equipo y el del rival (team preview)
    raw = text.lower()
    for sep in _SEP_PREVIEW:
        k = raw.find(sep)
        if k > 0:
            before = sum(1 for x in pos if x < k)
            after = sum(1 for x in pos if x > k)
            if before >= 3 and after >= 3:
                p.split_at = k
                break

    n = len(mons)
    if _has(t, "formatos", "copas disponibles", "que copas", "que formatos"):
        p.intent = "formats"
    elif _has(t, "ayuda", "que puedes hacer", "como funciona", "comandos"):
        p.intent = "help"
    elif p.split_at is not None or (_has(t, "que 3 llevo", "que tres llevo", "cuales llevo", "llevar", "team preview",
                                         "preview") and n >= 6):
        p.intent = "preview"
    elif n >= 3 and (_has(t, "practic", "entren", "solo con mis", "solo con estos", "con mis pokemon", "entre estos",
                          "de estos", "usando solo") or (_has(t, "gbl", "battle league", "liga de combate")
                                                     and _has(t, "play pokemon", "play! pokemon", "torneo", "campeonato"))):
        p.intent = "practice"
    elif n >= 2 and _has(t, "sustitu", "reemplaz", "a quien saco", "quien sobra", "a quien cambio", "que cambio",
                         "que cambiaria", "cambiar a", "mejorar", "mejora mi", "mejoro", "corrig", "correccion",
                         "carencia", "que le falta", "que me falta"):
        p.intent = "improve"
    elif n >= 1 and (_has(t, "fortalez", "puntos fuertes", "puntos debiles", "pros y contras", "evalua", "evaluacion")
                     or (n >= 2 and _has(t, "debilidades"))):
        p.intent = "report"
    elif 1 <= n < size_of(fmt) and _has(t, "arma", "armar", "construy", "construir", "crea un equipo", "crear un equipo",
                                         "crea equipo", "hazme", "haz un equipo", "genera", "equipo alrededor",
                                         "equipo en torno", "basado en", "a partir de", "complet", "equipo con",
                                         "equipo para"):
        p.intent = "build"
    elif n == 0:
        if _has(t, "top", "ranking", "mejores", "meta", "rankeados", "lista", "quien domina", "fuertes"):
            p.intent = "top"
        else:
            p.intent = "help"
    elif _has(t, "counter", "contrarrest", "como le gano", "como gano", "como venzo", "como vencer", "le gana a",
              "le ganan", "quien le gana", "que le gana", "que gana a", "derrotar", "amenaza para") and n == 1:
        p.intent = "counters"
    elif _has(t, "sugier", "sugerencia", "tercer", "que agrego", "que anado", "que meto", "falta",
              "recomienda", "acompan", "con quien", "pareja", "socio", "cuarto", "quinto", "sexto") \
            and n < (6 if fmt.startswith("pp-") else 3):
        p.intent = "suggest"
    elif n == 1:
        p.intent = "info"
    elif n == 2:
        p.intent = "suggest" if _has(t, "equipo", "team") and not _has(t, " vs ", "contra", "gana", "pelea") else "sim"
    else:
        p.intent = "team"
        if n > 3 and not fmt.startswith("pp-") and not explicit:
            p.fmt = "pp-championship"  # más de 3 Pokémon: equipo de Play! Pokémon
    return p


EXAMPLES = """Puedo responder sin IA a preguntas como estas (escribe los nombres de los Pokémon en inglés o como en PvPoke):
  • top 10 de Liga Super Ball
  • mejores leads de Ultra Ball
  • analiza mi equipo: Medicham, Azumarill, Registeel
  • tengo Medicham y Azumarill, ¿qué tercero me conviene?
  • arma un equipo con Medicham (o con dos o tres Pokémon base)
  • torneo Play! Pokémon: arma un equipo con Medicham y Azumarill
  • fortalezas y debilidades de Medicham, Azumarill, Registeel
  • ¿a quién sustituyo en Medicham, Azumarill, Registeel?
  • tríos para practicar en GBL con mi equipo de torneo: Medicham, Azumarill, Registeel, Lickitung, Altaria, Quagsire
  • ¿quién gana Stunfisk de Galar vs Azumarill con 1 escudo?
  • counters de Clefable en Super Ball
  • info de Swampert oscuro
  • torneo Play! Pokémon: analiza Medicham, Azumarill, Registeel, Lickitung, Altaria, Quagsire
  • qué 3 llevo: Medicham, Azumarill, Registeel, Lickitung, Altaria, Quagsire | rival: Melmetal, Clefable, Cramorant, Florges, Corsola Galarian, Quagsire
Formatos: Super / Ultra / Master Ball, Play! Pokémon (torneo), LAIC y copas de PvPoke (por ejemplo «mountain»).
Para conversar libremente (explicaciones, estrategia) configura una IA en Ajustes."""


def _describe(p: Parsed, tb: Toolbox) -> str:
    names = {"top": "ranking", "info": "ficha", "sim": "combate 1v1", "counters": "counters", "team": "análisis de equipo",
             "suggest": "construir equipo", "preview": "qué 3 llevar", "formats": "formatos", "help": "ayuda",
             "build": "construir equipo", "improve": "sustituciones", "report": "fortalezas y debilidades",
             "practice": "armar equipo solo con tus Pokémon"}
    parts = [f"Entendí: {names[p.intent]}"]
    if p.intent not in ("formats", "help"):
        parts.append(f"formato {p.fmt}" + ("" if p.fmt_explicit else " (por defecto)"))
    if p.pokemon:
        parts.append("Pokémon: " + ", ".join(p.pokemon))
    if p.shields is not None:
        parts.append(f"{p.shields} escudo(s)")
    line = " · ".join(parts)
    if p.corrections:
        line += "\nCorregí por parecido: " + ", ".join(p.corrections)
    if p.unknown:
        line += "\nNo reconocí: " + "; ".join(p.unknown)
    return line


def answer(tb: Toolbox, text: str) -> str:
    p = parse(tb, text)
    head = _describe(p, tb)
    fmt = p.fmt
    if p.unknown:
        # No se responde con datos parciales: podría inducir a error
        return (head + "\n\nCorrige esos nombres (en inglés o como aparecen en PvPoke) y vuelve a preguntar. "
                "Las formas oscuras, de Galar, etc. solo existen si el juego las tiene.")
    if p.intent == "help":
        return EXAMPLES
    if p.intent == "formats":
        return render("list_formats", tb.call("list_formats", {}))
    if p.intent == "top":
        return head + "\n\n" + render("top_rankings", tb.call("top_rankings", {
            "format": fmt, "category": p.category, "n": p.n or 15}))
    if p.intent == "info":
        return head + "\n\n" + render("pokemon_info", tb.call("pokemon_info", {"name": p.pokemon[0], "format": fmt}))
    if p.intent == "counters":
        return head + "\n\n" + render("find_counters", tb.call("find_counters", {"target": p.pokemon[0], "format": fmt}))
    if p.intent == "sim":
        args: dict[str, Any] = {"pokemon_a": p.pokemon[0], "pokemon_b": p.pokemon[1], "format": fmt}
        if p.shields is not None:
            args.update(shields_a=p.shields, shields_b=p.shields)
        return head + "\n\n" + render("simulate_battle", tb.call("simulate_battle", args))
    if p.intent == "suggest":   # «qué tercero me conviene»: misma función que armar equipo
        return head + "\n\n" + render("build_team", tb.call("build_team", {"seeds": p.pokemon, "format": fmt,
                                                                             "alternatives": min(p.n or 5, 20)}))
    if p.intent == "build":
        return head + "\n\n" + render("build_team", tb.call("build_team", {"seeds": p.pokemon, "format": fmt,
                                                                             "alternatives": min(p.n or 3, 20)}))
    if p.intent == "improve":
        return head + "\n\n" + render("improve_team", tb.call("improve_team", {"team": p.pokemon[:6], "format": fmt}))
    if p.intent == "report":
        return head + "\n\n" + render("team_report", tb.call("team_report", {"team": p.pokemon[:6], "format": fmt}))
    if p.intent == "practice":
        gbl = fmt if not fmt.startswith("pp-") and fmt.endswith(("great", ":1500")) else "gbl-great"
        head = head.replace(f"formato {p.fmt}", f"formato {gbl}")
        return head + "\n\n" + render("build_team", tb.call("build_team", {"pool": p.pokemon[:12], "format": gbl,
                                                                             "alternatives": min(p.n or 10, 20)}))
    if p.intent == "team":
        return head + "\n\n" + render("analyze_team", tb.call("analyze_team", {"team": p.pokemon[:6], "format": fmt}))
    if p.intent == "preview":
        if p.split_at is not None:
            mine = [s for s, x in zip(p.pokemon, p.positions) if x < p.split_at]
            theirs = [s for s, x in zip(p.pokemon, p.positions) if x > p.split_at]
        else:
            mine, theirs = p.pokemon[:6], p.pokemon[6:12]
        if not fmt.startswith("pp-"):
            fmt = "pp-championship"
        head = head.replace(f"formato {p.fmt}", f"formato {fmt}")
        head += f"\nMi equipo: {', '.join(mine)}\nRival: {', '.join(theirs)}"
        return head + "\n\n" + render("team_preview", tb.call("team_preview", {
            "my_team": mine, "their_team": theirs, "format": fmt}))
    return EXAMPLES
