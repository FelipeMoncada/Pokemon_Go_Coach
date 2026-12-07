import pytest

from pogo_coach.gamemaster import (DOUBLE_RESISTED, RESISTED, SUPER_EFFECTIVE, calc_cp, compute_stats,
                                   effectiveness)


def test_effectiveness_basic():
    assert effectiveness("water", ["fire"]) == SUPER_EFFECTIVE
    assert effectiveness("fire", ["water"]) == RESISTED
    assert effectiveness("ground", ["flying"]) == DOUBLE_RESISTED
    # Doble debilidad y debilidad + resistencia
    assert effectiveness("ice", ["dragon", "flying"]) == pytest.approx(SUPER_EFFECTIVE ** 2)
    assert effectiveness("grass", ["ground", "steel"]) == pytest.approx(1.0, abs=1e-6)
    assert effectiveness("poison", ["ground", "steel"]) == pytest.approx(RESISTED * DOUBLE_RESISTED)


def test_default_stats_respect_cap(gm):
    for sid in ("azumarill", "medicham", "registeel", "melmetal", "stunfisk_galarian"):
        st = compute_stats(gm.species[sid], 1500)
        assert st.cp <= 1500
        assert st.cp == calc_cp(gm.species[sid].base, st.ivs, st.level)


def test_explicit_ivs_search_highest_level(gm):
    sp = gm.species["medicham"]
    st = compute_stats(sp, 1500, ivs=(15, 15, 15))
    assert st.cp <= 1500
    assert calc_cp(sp.base, (15, 15, 15), st.level + 0.5) > 1500


@pytest.mark.parametrize("query,expected", [
    ("Azumarill", "azumarill"), ("azumaril", "azumarill"), ("Stunfisk de Galar", "stunfisk_galarian"),
    ("Stunfisk (Galarian)", "stunfisk_galarian"), ("mega medicham", "medicham_mega"),
    ("Swampert oscuro", "swampert_shadow"), ("swampert_shadow", "swampert_shadow"),
])
def test_find_species(gm, query, expected):
    assert gm.find_species(query).species_id == expected


def test_unknown_species_returns_none(gm):
    assert gm.find_species("Agumon") is None


def test_cup_filters(gm):
    # LAIC 2027 según PvPoke: excluye acero; incluye megas listadas explícitamente
    assert not gm.cup_allows(gm.species["registeel"], "laic2027", 1500)[0]
    assert gm.cup_allows(gm.species["mawile_mega"], "laic2027", 1500)[0]
    # Liga abierta excluye megas
    assert not gm.cup_allows(gm.species["medicham_mega"], "all", 1500)[0]
    assert gm.cup_allows(gm.species["medicham"], "all", 1500)[0]
