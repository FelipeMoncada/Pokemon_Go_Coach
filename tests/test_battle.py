import pytest

from pogo_coach import data
from pogo_coach.battle import make_build, rating, simulate


def _b(gm, rows, sid):
    ms = next((r["moveset"] for r in rows if r["speciesId"] == sid), None)
    return make_build(gm, gm.species[sid], 1500, ranking_moveset=ms)


def test_mirror_is_even(gm, great_rankings):
    """En un espejo el empate de CMP se resuelve al azar en el juego: rating promediado ~500."""
    a = _b(gm, great_rankings, "azumarill")
    for sh in ((0, 0), (1, 1), (2, 2)):
        assert abs(rating(a, a, sh) - 500) <= 1


def test_ratings_complementary_and_bounded(gm, great_rankings):
    a = _b(gm, great_rankings, "medicham")
    b = _b(gm, great_rankings, "registeel")
    r = simulate(a, b, (1, 1))
    assert all(0 <= x <= 1000 for x in r.ratings)
    assert (r.ratings[0] > 500) == (r.ratings[1] < 500)


def test_shielded_charged_moves_deal_one_damage(gm, great_rankings):
    a = _b(gm, great_rankings, "medicham")
    b = _b(gm, great_rankings, "azumarill")
    r = simulate(a, b, (2, 2), shield_policy="always", with_log=True)
    assert any("escudado" in line for line in r.log)


@pytest.mark.parametrize("category,shields,threshold", [("closers", (0, 0), 0.88), ("leads", (1, 1), 0.85)])
def test_agreement_with_pvpoke_published_matchups(gm, category, shields, threshold):
    """Contraste con los 5 mejores enfrentamientos y 5 counters que PvPoke publica por rol.

    'closers' = escenario 0-0 y 'leads' = 1-1 en PvPoke (rankingScenarios del gamemaster).
    Son casos extremos (más fáciles de acertar que un emparejamiento promedio); los umbrales
    son conservadores respecto a lo medido al escribir el test (~0,93 y ~0,90).
    """
    rows = data.rankings("all", 1500, category)
    agree = total = 0
    for x in rows[:150]:
        a = _b(gm, rows, x["speciesId"])
        for m in x["matchups"] + x["counters"]:
            if m["opponent"] not in gm.species:
                continue
            ours = rating(a, _b(gm, rows, m["opponent"]), shields)
            total += 1
            agree += (ours > 500) == (m["rating"] > 500)
    assert total > 1000
    assert agree / total >= threshold
