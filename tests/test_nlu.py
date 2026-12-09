import pytest

from pogo_coach.nlu import answer, parse
from pogo_coach.tools import Toolbox


@pytest.fixture(scope="module")
def tb(gm):
    return Toolbox(gm)


@pytest.mark.parametrize("q,intent,fmt,mons", [
    ("top 10 de Liga Super Ball", "top", "gbl-great", []),
    ("mejores leads de ultra ball", "top", "gbl-ultra", []),
    ("Analiza mi equipo: Medicham, Azumarill, Registeel", "team", "gbl-great", ["medicham", "azumarill", "registeel"]),
    ("analiza mi equipo medicham azumarill registeel", "team", "gbl-great", ["medicham", "azumarill", "registeel"]),
    ("Tengo Medicham y Azumarill, ¿qué tercero me conviene?", "suggest", "gbl-great", ["medicham", "azumarill"]),
    ("¿Quién gana Stunfisk de Galar vs Azumarill con 1 escudo?", "sim", "gbl-great", ["stunfisk_galarian", "azumarill"]),
    ("counters de Clefable en Super Ball", "counters", "gbl-great", ["clefable"]),
    ("info de Swampert oscuro", "info", "gbl-great", ["swampert_shadow"]),
    ("tengo Lapras y Swalot para LAIC 2027, ¿qué tercero me conviene?", "suggest", "pp-laic2027", ["lapras", "swalot"]),
    ("torneo Play! Pokémon: analiza Medicham, Azumarill, Registeel, Lickitung, Altaria, Quagsire", "team",
     "pp-championship", ["medicham", "azumarill", "registeel", "lickitung", "altaria", "quagsire"]),
])
def test_parse(tb, q, intent, fmt, mons):
    p = parse(tb, q)
    assert (p.intent, p.fmt, p.pokemon) == (intent, fmt, mons)


def test_shields_and_typos(tb):
    assert parse(tb, "Medicham vs Azumarill con 2 escudos").shields == 2
    assert parse(tb, "Medicham vs Azumarill sin escudos").shields == 0
    p = parse(tb, "Analiza mi equipo: Medicham, Azumaril, Regsteel")
    assert p.pokemon == ["medicham", "azumarill", "registeel"] and len(p.corrections) == 2


def test_preview_split(tb):
    p = parse(tb, "qué 3 llevo: Medicham, Azumarill, Registeel, Lickitung, Altaria, Quagsire | rival: "
                  "Melmetal, Clefable, Cramorant, Florges, Corsola Galarian, Quagsire")
    assert p.intent == "preview" and p.split_at is not None
    out = answer(tb, "qué 3 llevo: Medicham, Azumarill, Registeel, Lickitung, Altaria, Quagsire | rival: "
                     "Melmetal, Clefable, Cramorant, Florges, Corsola Galarian, Quagsire")
    assert "Trío más seguro" in out and "Rival: melmetal" in out


def test_nonexistent_form_is_reported_not_guessed(tb):
    out = answer(tb, "quien gana entre stunfisk de galar y medicham oscuro")
    assert "No reconocí" in out and "Escudos" not in out


def test_base_name_with_forms(tb):
    out = answer(tb, "counters de Giratina en ultra")
    assert "varias formas" in out and "Counters de Giratina" in out


def test_help_without_pokemon(tb):
    assert "Puedo responder sin IA" in answer(tb, "hola, ¿qué puedes hacer?")
