"""Agente conversacional: Gemini (API REST, function calling) + herramientas deterministas."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from . import config, net
from .tools import Toolbox, gemini_function_declarations

SYSTEM_PROMPT = """Eres un entrenador (coach) de combate PvP de Pokémon GO. Respondes en español, con precisión y sin complacencia.

Formatos:
- GO Battle League (GBL): equipos de 3, ligas Super (1500 PC), Ultra (2500 PC), Master y copas temporales.
- Play! Pokémon (torneos oficiales): Liga Super Ball, equipo registrado de hasta 6 que no cambia en el torneo, se eligen 3 por juego, la lista del rival (especies, PC y ataques) es visible, sin números de Pokédex repetidos, mejor de 3.

Reglas estrictas:
1. NUNCA inventes estadísticas, rankings, daños, resultados de combate ni movimientos: obténlos SIEMPRE con las herramientas. Si una herramienta no da el dato, dilo.
2. Las herramientas usan nombres en inglés. Traduce los nombres en español (p. ej. "Contraataque" -> "Counter", "oscuro" -> "Shadow", "de Galar" -> "Galarian").
3. Si el usuario no indica formato, asume gbl-great y dilo explícitamente.
4. Distingue fuentes: rankings = PvPoke (simulación + ajuste editorial, no uso real); ratings de combate = simulador propio aproximado (~90 % de acuerdo ganar/perder con PvPoke en sus enfrentamientos publicados). Recuerda estas limitaciones cuando sean relevantes para la decisión.
5. Para evaluar o construir equipos usa analyze_team y suggest_team_members; para Play! Pokémon con equipo rival conocido usa team_preview.
6. Explica el porqué (tipos, presión de escudos, ataques rápidos, roles lead/switch/closer) apoyándote en los números devueltos. Sé conciso: tablas o viñetas cortas.
7. Si la pregunta es ambigua (qué Pokémon, qué formato, qué ataques), pregunta antes de suponer.
"""


class LLMError(RuntimeError):
    pass


def _post(model: str, body: dict[str, Any], key: str) -> dict[str, Any]:
    url = f"{config.GEMINI_API_BASE}/models/{model}:generateContent"
    try:
        r = net.post_json(url, body, headers={"x-goog-api-key": key}, timeout=120)
    except net.NetError as exc:
        raise LLMError(str(exc)) from exc
    if r.status_code != 200:
        try:
            msg = r.json().get("error", {}).get("message", r.text)
        except ValueError:
            msg = r.text
        raise LLMError(f"Gemini respondió {r.status_code}: {msg[:500]}")
    return r.json()


def list_models(key: str | None = None) -> list[dict[str, Any]]:
    key = key or config.gemini_api_key()
    if not key:
        raise LLMError("Falta GEMINI_API_KEY.")
    try:
        r = net.get(f"{config.GEMINI_API_BASE}/models", headers={"x-goog-api-key": key},
                    params={"pageSize": 200}, timeout=60)
    except net.NetError as exc:
        raise LLMError(str(exc)) from exc
    if r.status_code != 200:
        raise LLMError(f"Gemini respondió {r.status_code}: {r.text[:300]}")
    return [{"name": m["name"].removeprefix("models/"), "displayName": m.get("displayName")}
            for m in r.json().get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])]


@dataclass
class ChatTurn:
    reply: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class CoachAgent:
    def __init__(self, toolbox: Toolbox | None = None, model: str | None = None, api_key: str | None = None,
                 max_tool_rounds: int = 8, max_tool_chars: int = 30_000):
        self.toolbox = toolbox or Toolbox()
        self.model = model or config.GEMINI_MODEL
        self.api_key = api_key or config.gemini_api_key()
        self.max_tool_rounds = max_tool_rounds
        self.max_tool_chars = max_tool_chars
        self.history: list[dict[str, Any]] = []

    def reset(self) -> None:
        self.history.clear()

    def _tool_payload(self, result: dict[str, Any]) -> dict[str, Any]:
        text = json.dumps(result, ensure_ascii=False)
        if len(text) > self.max_tool_chars:
            return {"truncated": True, "partial": text[: self.max_tool_chars]}
        return result

    def ask(self, message: str) -> ChatTurn:
        if not self.api_key:
            raise LLMError("Falta GEMINI_API_KEY (ver .env.example). Sin clave use el modo de comandos.")
        checkpoint = len(self.history)
        try:
            return self._ask(message)
        except Exception:
            del self.history[checkpoint:]  # no dejar el historial en un estado inconsistente
            raise

    def _ask(self, message: str) -> ChatTurn:
        self.history.append({"role": "user", "parts": [{"text": message}]})
        calls_log: list[dict[str, Any]] = []
        for _ in range(self.max_tool_rounds + 1):
            body = {
                "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
                "contents": self.history,
                "tools": [{"functionDeclarations": gemini_function_declarations()}],
                "generationConfig": {"temperature": 0.3},
            }
            resp = _post(self.model, body, self.api_key)
            cands = resp.get("candidates") or []
            if not cands or "content" not in cands[0]:
                reason = (cands[0].get("finishReason") if cands else None) or resp.get("promptFeedback")
                raise LLMError(f"Respuesta vacía de Gemini ({reason}).")
            content = cands[0]["content"]
            content.setdefault("role", "model")
            self.history.append(content)  # se conserva tal cual (incluye thoughtSignature si existe)
            fcalls = [p["functionCall"] for p in content.get("parts", []) if "functionCall" in p]
            if not fcalls:
                text = "".join(p.get("text", "") for p in content.get("parts", []) if not p.get("thought"))
                return ChatTurn(reply=text.strip(), tool_calls=calls_log)
            responses = []
            for fc in fcalls:
                name, args = fc.get("name"), fc.get("args") or {}
                result = self.toolbox.call(name, args)
                calls_log.append({"name": name, "args": args, "error": result.get("error")})
                part: dict[str, Any] = {"functionResponse": {"name": name, "response": self._tool_payload(result)}}
                if fc.get("id"):
                    part["functionResponse"]["id"] = fc["id"]
                responses.append(part)
            self.history.append({"role": "user", "parts": responses})
        raise LLMError("Demasiadas rondas de herramientas sin respuesta final.")
