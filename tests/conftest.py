import pytest

from pogo_coach import data
from pogo_coach.gamemaster import GameMaster


@pytest.fixture(scope="session")
def gm():
    try:
        return GameMaster(data.gamemaster())
    except data.DataError as exc:  # sin red ni caché
        pytest.skip(f"Datos de PvPoke no disponibles: {exc}")


@pytest.fixture(scope="session")
def great_rankings(gm):
    return data.rankings("all", 1500)
