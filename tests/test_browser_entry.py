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
