"""El punto de entrada de la web app también funciona en CPython (misma lógica que en Pyodide)."""
import json

from pogo_coach import browser, net


def test_with_params():
    assert net._with_params("https://x/y", {"a": 1, "b": "c d"}) == "https://x/y?a=1&b=c+d"
    assert net._with_params("https://x/y?k=1", {"a": 1}) == "https://x/y?k=1&a=1"
    assert net._with_params("https://x/y", None) == "https://x/y"


def test_browser_entry_points(gm, monkeypatch):
    monkeypatch.setattr(browser, "_toolbox", browser.Toolbox(gm))
    r = json.loads(browser.init())
    assert r["ok"] and r["result"]["gamemaster"]
    r = json.loads(browser.command("/top gbl-great 3"))
    assert r["ok"] and "Ranking PvPoke" in r["result"]["reply"]
    r = json.loads(browser.chat("hola", "", "m"))
    assert not r["ok"] and "clave" in r["error"]
    assert json.loads(browser.reset())["ok"]


def test_structured_entry_points(gm, monkeypatch):
    monkeypatch.setattr(browser, "_toolbox", browser.Toolbox(gm))
    sp = json.loads(browser.species("pp-championship"))
    assert sp["ok"] and len(sp["result"]) > 500
    ids = [x[0] for x in sp["result"]]
    assert "mimikyu" not in ids                     # excluido de esa copa según PvPoke
    ranks = [x[2] for x in sp["result"]]
    assert ranks == sorted(ranks)
    r = json.loads(browser.run_tool("simulate_battle", json.dumps({"pokemon_a": "medicham", "pokemon_b": "azumarill",
                                                                     "format": "gbl-great", "shields_a": 1, "shields_b": 0})))
    assert r["ok"] and "Escudos 1-0" in r["result"]["reply"]
    assert not json.loads(browser.run_tool("build_team", "{malo"))["ok"]
    assert json.loads(browser.formats())["ok"]


def test_moves_and_followup_teams(gm, monkeypatch):
    monkeypatch.setattr(browser, "_toolbox", browser.Toolbox(gm))
    mv = json.loads(browser.moves("medicham", "gbl-great"))["result"]
    fast_ids = [m["id"] for m in mv["fast"]]
    assert mv["default"]["fast"] in fast_ids and "COUNTER" in fast_ids
    assert all(c in [m["id"] for m in mv["charged"]] for c in mv["default"]["charged"])
    assert not json.loads(browser.moves("agumon"))["ok"]
    # ataques elegidos por el usuario llegan al simulador
    r = json.loads(browser.run_tool("simulate_battle", json.dumps({
        "pokemon_a": {"name": "medicham", "fast_move": "COUNTER", "charged_moves": ["ICE_PUNCH", "PSYCHIC"]},
        "pokemon_b": "azumarill", "format": "gbl-great"})))["result"]
    assert "COUNTER | ICE_PUNCH, PSYCHIC" in r["reply"]
    # equipos para los botones de seguimiento
    r = json.loads(browser.run_tool("build_team", json.dumps({"seeds": ["medicham"], "format": "gbl-great",
                                                               "alternatives": 2})))["result"]
    assert len(r["teams"]) == 2 and all(len(t["members"]) == 3 and t["members"][0] == "medicham" for t in r["teams"])
    r = json.loads(browser.run_tool("improve_team", json.dumps({"team": ["medicham", "azumarill", "registeel"],
                                                                 "format": "gbl-great"})))["result"]
    assert r["teams"][0]["members"] == ["medicham", "azumarill", "registeel"]
    if len(r["teams"]) > 1:
        assert len(set(r["teams"][1]["members"])) == 3


def test_result_teams_keep_their_own_moves(gm, monkeypatch):
    """Cada equipo devuelto lleva los ataques exactos de sus miembros (no los de otro equipo)."""
    monkeypatch.setattr(browser, "_toolbox", browser.Toolbox(gm))
    zap = {"name": "registeel", "fast_move": "LOCK_ON", "charged_moves": ["FLASH_CANNON", "ZAP_CANNON"]}
    r = json.loads(browser.run_tool("analyze_team", json.dumps({"team": [zap, "medicham", "azumarill"],
                                                                 "format": "gbl-great"})))["result"]
    t = r["teams"][0]
    assert t["moves"]["registeel"] == {"fast": "LOCK_ON", "charged": ["FLASH_CANNON", "ZAP_CANNON"]}
    assert set(t["moves"]) == {"registeel", "medicham", "azumarill"}
    r2 = json.loads(browser.run_tool("analyze_team", json.dumps({"team": ["registeel", "medicham", "azumarill"],
                                                                  "format": "gbl-great"})))["result"]
    assert r2["teams"][0]["moves"]["registeel"]["charged"] != ["FLASH_CANNON", "ZAP_CANNON"]
    r3 = json.loads(browser.run_tool("build_team", json.dumps({"seeds": [zap], "format": "gbl-great",
                                                                "alternatives": 2})))["result"]
    for team in r3["teams"]:
        assert team["moves"]["registeel"]["charged"] == ["FLASH_CANNON", "ZAP_CANNON"]
        assert set(team["moves"]) == set(team["members"])
