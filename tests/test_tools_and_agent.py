import json

import pytest

from pogo_coach import agent as agent_mod
from pogo_coach.commands import parse_pokemon, parse_team, run_command
from pogo_coach.tools import Toolbox, gemini_function_declarations


@pytest.fixture(scope="module")
def tb(gm):
    return Toolbox(gm)


def test_parse_team():
    t = parse_team("Medicham:COUNTER/ICE_PUNCH/PSYCHIC, Azumarill")
    assert t[0] == {"name": "Medicham", "fast_move": "COUNTER", "charged_moves": ["ICE_PUNCH", "PSYCHIC"]}
    assert parse_pokemon(" Azumarill ") == {"name": "Azumarill"}


def test_tool_errors_are_reported_not_raised(tb):
    assert "error" in tb.call("pokemon_info", {"name": "Agumon"})
    assert "error" in tb.call("simulate_battle", {"pokemon_a": {"name": "Medicham", "fast_move": "WATER_GUN"},
                                                  "pokemon_b": "Azumarill"})
    assert "error" in tb.call("no_existe", {})
    assert "error" in tb.call("analyze_team", {"team": []})


def test_analyze_team_gbl(tb):
    r = tb.call("analyze_team", {"team": ["Medicham", "Azumarill", "Registeel"], "format": "gbl-great", "meta_size": 20})
    assert "error" not in r
    assert 0 <= r["metrics"]["coverage"] <= 1
    assert len(r["members"]) == 3 and r["metaSize"] == 20
    json.dumps(r)  # serializable


def test_play_pokemon_duplicate_dex_warning(tb):
    r = tb.call("analyze_team", {"team": ["Stunfisk", "Stunfisk (Galarian)", "Azumarill"], "format": "pp-championship",
                                 "meta_size": 10})
    assert any("Pokédex" in w for w in r["warnings"])


def test_team_preview(tb):
    mine = ["Medicham", "Azumarill", "Registeel", "Lickitung", "Stunfisk (Galarian)", "Altaria"]
    theirs = ["Melmetal", "Clefable", "Cramorant", "Quagsire", "Florges", "Corsola (Galarian)"]
    r = tb.call("team_preview", {"my_team": mine, "their_team": theirs})
    assert len(r["recommendedMaximin"]["trio"]) == 3
    assert len(r["matrix"]["ratings"]) == 6


def test_function_declarations_are_complete(tb):
    decls = gemini_function_declarations()
    assert {d["name"] for d in decls} == set(tb.registry())
    for d in decls:
        assert d["parameters"]["type"] == "object"


def test_command_mode(tb):
    out = run_command(tb, "/top gbl-great 5")
    assert out.count("\n") >= 5
    assert "Error" in run_command(tb, "/sim Agumon vs Azumarill")


class _FakeResp:
    def __init__(self, payload, status=200):
        self._p, self.status_code, self.text = payload, status, json.dumps(payload)

    def json(self):
        return self._p


def test_agent_function_calling_loop(tb, monkeypatch):
    calls = []

    def fake_post(url, json, headers=None, timeout=None):
        calls.append(json)
        if len(calls) == 1:
            return _FakeResp({"candidates": [{"content": {"role": "model", "parts": [
                {"functionCall": {"name": "top_rankings", "args": {"format": "gbl-great", "n": 3}},
                 "thoughtSignature": "abc"}]}}]})
        # la segunda petición debe incluir la respuesta de la herramienta y conservar la firma
        last = json["contents"][-1]["parts"][0]["functionResponse"]
        assert last["name"] == "top_rankings" and len(last["response"]["rankings"]) == 3
        assert json["contents"][-2]["parts"][0]["thoughtSignature"] == "abc"
        return _FakeResp({"candidates": [{"content": {"role": "model", "parts": [{"text": "Top 3 listo."}]}}]})

    monkeypatch.setattr(agent_mod.net, "post_json", fake_post)
    ag = agent_mod.CoachAgent(tb, model="test-model", api_key="fake")
    turn = ag.ask("¿Cuál es el top 3 de Super Ball?")
    assert turn.reply == "Top 3 listo."
    assert turn.tool_calls[0]["name"] == "top_rankings"
    assert len(ag.history) == 4


def test_agent_rolls_back_history_on_error(tb, monkeypatch):
    monkeypatch.setattr(agent_mod.net, "post_json",
                        lambda *a, **k: _FakeResp({"error": {"message": "quota"}}, status=429))
    ag = agent_mod.CoachAgent(tb, model="m", api_key="fake")
    with pytest.raises(agent_mod.LLMError):
        ag.ask("hola")
    assert ag.history == []


def test_web_commands_mode(gm, monkeypatch):
    from fastapi.testclient import TestClient

    from pogo_coach import web
    monkeypatch.setattr(web, "_toolbox", Toolbox(gm))
    monkeypatch.setattr(web.config, "llm_api_key", lambda *a: None)
    c = TestClient(web.app)
    assert c.get("/").status_code == 200
    r = c.post("/api/chat", json={"message": "/top gbl-ultra 3"})
    assert r.status_code == 200 and r.json()["mode"] == "commands"
    assert "Ranking PvPoke" in r.json()["reply"]


def test_openai_compatible_agent_loop(tb, monkeypatch):
    """Groq/OpenRouter: tool_calls -> mensaje 'tool' con el resultado resumido en texto -> respuesta."""
    sent = []

    def fake_post(url, payload, headers=None, timeout=None):
        sent.append((url, payload, headers))
        msgs = payload["messages"]
        if msgs[-1]["role"] == "user":
            return _FakeResp({"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function",
                 "function": {"name": "analyze_team", "arguments": json.dumps(
                     {"team": ["Medicham", "Azumarill", "Registeel"], "format": "gbl-great", "meta_size": 10})}}]}}]})
        assert msgs[-1]["role"] == "tool" and msgs[-1]["tool_call_id"] == "c1"
        assert "Cobertura" in msgs[-1]["content"]          # texto resumido, no JSON
        assert msgs[0]["role"] == "system"
        return _FakeResp({"choices": [{"message": {"role": "assistant", "content": "<think>x</think>Buen equipo."}}]})

    monkeypatch.setattr(agent_mod.net, "post_json", fake_post)
    ag = agent_mod.make_agent("groq", tb, "m", "k")
    turn = ag.ask("analiza Medicham, Azumarill, Registeel")
    assert turn.reply == "Buen equipo."
    assert turn.tool_calls[0]["name"] == "analyze_team" and turn.tool_calls[0]["error"] is None
    assert sent[0][0] == "https://api.groq.com/openai/v1/chat/completions"
    assert sent[0][2]["Authorization"] == "Bearer k"
    assert sent[0][1]["tools"][0]["type"] == "function"


def test_openai_compatible_bad_arguments_reported(tb, monkeypatch):
    calls = []

    def fake_post(url, payload, headers=None, timeout=None):
        calls.append(payload)
        if len(calls) == 1:
            return _FakeResp({"choices": [{"message": {"role": "assistant", "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "top_rankings", "arguments": "{malo"}}]}}]})
        assert "JSON mal formado" in payload["messages"][-1]["content"]
        return _FakeResp({"choices": [{"message": {"role": "assistant", "content": "ok"}}]})

    monkeypatch.setattr(agent_mod.net, "post_json", fake_post)
    turn = agent_mod.make_agent("openrouter", tb, None, "k").ask("top")
    assert turn.reply == "ok" and turn.tool_calls[0]["error"]


def test_openrouter_model_list_filters_free_tool_models(monkeypatch):
    payload = {"data": [
        {"id": "a/model:free", "supported_parameters": ["tools", "temperature"]},
        {"id": "b/model:free", "supported_parameters": ["temperature"]},
        {"id": "c/paid", "supported_parameters": ["tools"]},
        {"id": "openrouter/free", "supported_parameters": ["tools"]},
    ]}
    monkeypatch.setattr(agent_mod.net, "get", lambda *a, **k: _FakeResp(payload))
    names = [m["name"] for m in agent_mod.list_models("k", "openrouter")]
    assert names == ["a/model:free", "openrouter/free"]


def test_anthropic_agent_loop(tb, monkeypatch):
    """Claude: tool_use -> tool_result en un mensaje de usuario -> texto final; contenido devuelto tal cual."""
    sent = []

    def fake_post(url, payload, headers=None, timeout=None):
        sent.append((url, json.loads(json.dumps(payload)), headers))
        last = payload["messages"][-1]
        if isinstance(last["content"], str):
            return _FakeResp({"stop_reason": "tool_use", "content": [
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "tool_use", "id": "tu1", "name": "top_rankings", "input": {"format": "gbl-great", "n": 3}}]})
        assert last["role"] == "user" and last["content"][0]["type"] == "tool_result"
        assert last["content"][0]["tool_use_id"] == "tu1" and "Ranking PvPoke" in last["content"][0]["content"]
        assert payload["messages"][-2]["content"][0]["signature"] == "sig"   # razonamiento devuelto sin cambios
        return _FakeResp({"stop_reason": "end_turn", "content": [{"type": "text", "text": "Listo."}]})

    monkeypatch.setattr(agent_mod.net, "post_json", fake_post)
    ag = agent_mod.make_agent("anthropic", tb, None, "k")
    turn = ag.ask("top 3")
    assert turn.reply == "Listo." and turn.tool_calls[0]["name"] == "top_rankings"
    url, body, headers = sent[0]
    assert url == "https://api.anthropic.com/v1/messages"
    assert body["model"] == "claude-opus-5-5" and body["fallbacks"] == "default" and "temperature" not in body
    assert body["tools"][0]["input_schema"]["type"] == "object" and body["system"]
    assert headers["x-api-key"] == "k" and headers["anthropic-version"]
    assert headers["anthropic-dangerous-direct-browser-access"] == "true"
    assert headers["anthropic-beta"] == "server-side-fallback-2026-07-01"


def test_anthropic_refusal_and_model_without_fallback(tb, monkeypatch):
    sent = []

    def fake_post(url, payload, headers=None, timeout=None):
        sent.append((payload, headers))
        return _FakeResp({"stop_reason": "refusal", "stop_details": {"category": "cyber"}, "content": []})

    monkeypatch.setattr(agent_mod.net, "post_json", fake_post)
    turn = agent_mod.make_agent("anthropic", tb, "claude-haiku-5-5", "k").ask("hola")
    assert "declinó" in turn.reply
    assert "fallbacks" not in sent[0][0] and "anthropic-beta" not in sent[0][1]


def test_openai_compatible_retries_without_temperature(tb, monkeypatch):
    bodies = []

    def fake_post(url, payload, headers=None, timeout=None):
        bodies.append(payload)
        if "temperature" in payload:
            return _FakeResp({"error": {"message": "Unsupported value: 'temperature'"}}, status=400)
        return _FakeResp({"choices": [{"message": {"role": "assistant", "content": "ok"}}]})

    monkeypatch.setattr(agent_mod.net, "post_json", fake_post)
    ag = agent_mod.make_agent("openai", tb, "algun-modelo", "k")
    assert ag.ask("hola").reply == "ok"
    assert "temperature" in bodies[0] and "temperature" not in bodies[1]
    assert ag.ask("otra").reply == "ok" and "temperature" not in bodies[-1]   # no vuelve a enviarla


def test_custom_provider_requires_https_base_and_model(tb):
    with pytest.raises(agent_mod.LLMError, match="https"):
        agent_mod._base("custom", "http://ejemplo.com/v1")
    assert agent_mod._base("custom", "https://mi-servidor.ejemplo/v1/") == "https://mi-servidor.ejemplo/v1"
    with pytest.raises(agent_mod.LLMError, match="modelo"):
        agent_mod.make_agent("openai", tb, None, "k").ask("hola")   # OpenAI sin modelo elegido
