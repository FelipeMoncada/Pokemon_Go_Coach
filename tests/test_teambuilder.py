import pytest

from pogo_coach.analysis import get_meta, resolve_format
from pogo_coach.nlu import parse
from pogo_coach import teambuilder as tbm
from pogo_coach.tools import Toolbox


@pytest.fixture(scope="module")
def tb(gm):
    return Toolbox(gm)


def _b(gm, fmt, name):
    return get_meta(gm, fmt).build_for(gm.find_species(name))


def test_build_gbl_from_one_seed(gm):
    g = resolve_format(gm, "gbl-great")
    r = tbm.build_team(gm, g, [_b(gm, g, "Medicham")])
    assert len(r["teams"]) == 3
    for t in r["teams"]:
        ids = [m["speciesId"] for m in t["members"]]
        assert len(ids) == 3 and ids[0] == "medicham"
        dex = [gm.species[i].dex for i in ids]
        assert len(set(dex)) == 3                                  # sin números de Pokédex repetidos
        assert set(t["roles"]) == {"lead", "switch", "closer"}
        assert {v["speciesId"] for v in t["roles"].values()} == set(ids)
    scores = [t["metrics"]["teamScore"] for t in r["teams"]]
    assert scores == sorted(scores, reverse=True)          # de mayor a menor puntuación


def test_build_gbl_is_optimal_for_two_seeds(gm):
    """Con 2 semillas la búsqueda es exhaustiva: ningún candidato da mejor objetivo que el primero."""
    g = resolve_format(gm, "gbl-great")
    seeds = [_b(gm, g, "Medicham"), _b(gm, g, "Azumarill")]
    r = tbm.build_team(gm, g, seeds)
    pool = tbm._Pool(gm, g, 50, 80)
    rows = [pool.row(s) for s in seeds]
    best = max(pool.score(rows + [c]) for c in pool.candidates({s.species.dex for s in seeds}))
    best = max((pool.score(rows + [c]) for c in pool.candidates({s.species.dex for s in seeds})), key=tbm.rank_key)
    m = r["teams"][0]["metrics"]
    assert m["teamScore"] == round(best[-1]) and m["coverage"] == best[0]   # el primero es el de mayor puntuación


def test_build_pp_team_of_six(gm):
    pp = resolve_format(gm, "pp-championship")
    r = tbm.build_team(gm, pp, [_b(gm, pp, "Medicham"), _b(gm, pp, "Azumarill")], alternatives=2)
    t = r["teams"][0]
    assert len(t["members"]) == 6 and "tripleCoverage" in t["metrics"] and t["bestTrios"]
    assert len({gm.species[m["speciesId"]].dex for m in t["members"]}) == 6


def test_build_rejects_full_team(gm):
    g = resolve_format(gm, "gbl-great")
    with pytest.raises(ValueError):
        tbm.build_team(gm, g, [_b(gm, g, n) for n in ("Medicham", "Azumarill", "Registeel")])


def test_improve_team(gm):
    g = resolve_format(gm, "gbl-great")
    r = tbm.improve_team(gm, g, [_b(gm, g, n) for n in ("Medicham", "Azumarill", "Registeel")])
    assert len(r["members"]) == 3
    if r["recommendedSwap"]:
        sw = r["recommendedSwap"]
        cur = r["current"]
        assert (sw["teamScore"], sw["coverage"]) > (cur["teamScore"], cur["coverage"])


def test_report_and_practice(gm):
    g = resolve_format(gm, "gbl-great")
    pp = resolve_format(gm, "pp-championship")
    rep = tbm.team_report(gm, g, [_b(gm, g, n) for n in ("Medicham", "Azumarill", "Registeel")])
    assert rep["strengths"] and rep["weaknesses"] and rep["roles"]
    six = [_b(gm, pp, n) for n in ("Medicham", "Azumarill", "Registeel", "Lickitung", "Altaria", "Quagsire")]
    pr = tbm.practice_from_pp(gm, six, g)
    assert len(pr["practiceTeams"]) == 3
    src = {b.species.species_id for b in six}
    for t in pr["practiceTeams"]:
        assert {m["speciesId"] for m in t["members"]} <= src


@pytest.mark.parametrize("q,intent", [
    ("arma un equipo con Medicham", "build"),
    ("torneo Play! Pokémon: arma un equipo con Medicham y Azumarill", "build"),
    ("fortalezas y debilidades de Medicham, Azumarill, Registeel", "report"),
    ("¿a quién sustituyo en Medicham, Azumarill, Registeel?", "improve"),
    ("¿qué carencias tiene mi equipo Medicham, Azumarill, Registeel?", "improve"),
    ("tríos para practicar en GBL con mi equipo de torneo: Medicham, Azumarill, Registeel, Lickitung, Altaria, Quagsire",
     "practice"),
    ("analiza mi equipo con Medicham, Azumarill, Registeel", "team"),
    ("¿a qué es débil Swampert?", "info"),
])
def test_new_intents(tb, q, intent):
    assert parse(tb, q).intent == intent


def test_tools_registered(tb):
    for name in ("build_team", "improve_team", "team_report"):
        assert name in tb.registry()
    assert "practice_teams" not in tb.registry()          # fusionada en build_team(pool=...)
    assert "error" not in tb.call("build_team", {"seeds": ["Medicham"], "format": "gbl-great", "alternatives": 1})


def test_practice_all_twenty_trios(gm):
    g = resolve_format(gm, "gbl-great")
    pp = resolve_format(gm, "pp-championship")
    six = [_b(gm, pp, n) for n in ("Medicham", "Azumarill", "Registeel", "Lickitung", "Altaria", "Pyukumuku")]
    r = tbm.practice_from_pp(gm, six, g, top=20)
    assert r["totalTrios"] == 20 and len(r["practiceTeams"]) == r["distinctTeams"]
    trios = {frozenset(m["speciesId"] for m in t["members"]) for t in r["practiceTeams"]}
    assert len(trios) == len(r["practiceTeams"])
    scores = [t["metrics"]["teamScore"] for t in r["practiceTeams"]]
    assert scores == sorted(scores, reverse=True)


def test_build_more_alternatives_and_full_sets(gm):
    g = resolve_format(gm, "gbl-great")
    r = tbm.build_team(gm, g, [_b(gm, g, "Registeel")], alternatives=10)
    assert len(r["teams"]) == 10
    assert len({frozenset(m["speciesId"] for m in t["members"]) for t in r["teams"]}) == 10
    for t in r["teams"]:
        for m in t["members"]:
            # dos cargados salvo especies que solo pueden aprender uno (Pyukumuku)
            assert len(m["chargedMoves"]) == 2 or m["onlyOneCharged"]


def test_set_line_flags_single_charged():
    from pogo_coach.commands import set_line
    line = set_line({"name": "Pyukumuku", "fastMove": "SOAK", "chargedMoves": ["MIRROR_COAT"], "onlyOneCharged": True})
    assert "solo puede aprender 1 cargado" in line


def test_pp_build_sorted_by_coverage(gm):
    pp = resolve_format(gm, "pp-championship")
    r = tbm.build_team(gm, pp, [_b(gm, pp, "Medicham")], alternatives=10)
    keys = [(t["metrics"]["coverage"], t["metrics"]["robustCoverage"], t["metrics"]["tripleCoverage"]) for t in r["teams"]]
    assert len(keys) == 10 and keys == sorted(keys, reverse=True) and r["orderedBy"] == "coverage"


def test_gbl_teams_with_same_backline_count_as_one(gm):
    g = resolve_format(gm, "gbl-great")
    r = tbm.build_team(gm, g, [_b(gm, g, "Registeel")], alternatives=10)
    backs = [frozenset((t["roles"]["switch"]["speciesId"], t["roles"]["closer"]["speciesId"])) for t in r["teams"]]
    assert len(backs) == len(set(backs)) == 10            # ningún par cambio+cierre repetido
    for t in r["teams"]:
        lead = t["roles"]["lead"]["speciesId"]
        for alt in t.get("altLeads", []):                  # leads alternativos: distintos y con peor puntuación
            assert alt["speciesId"] != lead and alt["teamScore"] <= t["metrics"]["teamScore"]
    scores = [t["metrics"]["teamScore"] for t in r["teams"]]
    assert scores == sorted(scores, reverse=True)


def test_practice_groups_backlines(gm):
    g = resolve_format(gm, "gbl-great")
    pp = resolve_format(gm, "pp-championship")
    six = [_b(gm, pp, n) for n in ("Medicham", "Azumarill", "Registeel", "Lickitung", "Altaria", "Pyukumuku")]
    r = tbm.practice_from_pp(gm, six, g, top=20)
    assert r["totalTrios"] == 20 and len(r["practiceTeams"]) == r["distinctTeams"] <= 20
    backs = [frozenset((t["roles"]["switch"]["speciesId"], t["roles"]["closer"]["speciesId"])) for t in r["practiceTeams"]]
    assert len(backs) == len(set(backs))


def test_suggest_routes_to_build(tb):
    from pogo_coach.nlu import answer
    out = answer(tb, "Tengo Medicham y Azumarill, ¿qué tercero me conviene?")
    assert "Equipos construidos" in out and "mayor a menor puntuación" in out
    assert "suggest_team_members" not in tb.registry()           # ya no se ofrece como herramienta separada


def test_build_team_pool_mode(tb):
    six = ["Medicham", "Azumarill", "Registeel", "Lickitung", "Altaria", "Pyukumuku"]
    r = tb.call("build_team", {"pool": six, "format": "gbl-great", "alternatives": 20})
    assert "error" not in r and r["mode"] == "pool" and r["totalTrios"] == 20
    ids = {gm_id for t in r["practiceTeams"] for gm_id in (m["speciesId"] for m in t["members"])}
    assert ids <= {"medicham", "azumarill", "registeel", "lickitung", "altaria", "pyukumuku"}
    assert "error" in tb.call("build_team", {"pool": six, "format": "pp-championship"})   # solo GBL
    assert "error" in tb.call("build_team", {"format": "gbl-great"})                       # sin seeds ni pool
    # compatibilidad: practice_teams sigue funcionando como método
    assert tb.practice_teams(six)["mode"] == "pool"


def test_pool_intent_text(tb):
    from pogo_coach.nlu import answer, parse
    q = "arma equipos solo con mis pokemon: Medicham, Azumarill, Registeel, Lickitung"
    assert parse(tb, q).intent == "practice"
    assert "solo con tus Pokémon" in answer(tb, q)
