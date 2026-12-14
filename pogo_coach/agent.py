"""Agentes conversacionales con herramientas deterministas (function calling).

Proveedores:
* ``gemini``: API REST de Google (generateContent).
* ``anthropic``: Messages API de Claude (bloques ``tool_use`` / ``tool_result``).
* ``groq``, ``openrouter``, ``openai``, ``mistral``, ``deepseek``, ``xai``, ``cerebras``, ``together`` y
  ``custom`` (URL propia): API compatible con OpenAI (chat/completions con ``tools``). A estos se les envía el resultado de cada herramienta ya
  resumido en texto (``commands.render``) para gastar menos tokens, porque sus límites gratuitos
  de tokens por minuto son bajos.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import re

from . import config, net
from .tools import Toolbox, gemini_function_declarations

PROVIDERS: dict[str, dict[str, str]] = {
    "gemini": {"label": "Google Gemini", "default_model": "gemini-flash-latest"},
    # Modelos por defecto orientativos: los catálogos cambian; usar list_models para ver los vigentes.
    # default_model vacío = el usuario debe elegir uno con list_models («Cargar» en la app).
    "groq": {"label": "Groq", "base": "https://api.groq.com/openai/v1", "default_model": "openai/gpt-oss-20b"},
    "openrouter": {"label": "OpenRouter", "base": "https://openrouter.ai/api/v1", "default_model": "openrouter/free"},
    "anthropic": {"label": "Anthropic (Claude)", "base": "https://api.anthropic.com/v1", "default_model": "claude-opus-5-5",
                  "kind": "anthropic"},
    "openai": {"label": "OpenAI", "base": "https://api.openai.com/v1", "default_model": ""},
    "mistral": {"label": "Mistral", "base": "https://api.mistral.ai/v1", "default_model": "mistral-small-latest"},
    "deepseek": {"label": "DeepSeek", "base": "https://api.deepseek.com", "default_model": "deepseek-chat"},
    "xai": {"label": "xAI (Grok)", "base": "https://api.x.ai/v1", "default_model": ""},
    "cerebras": {"label": "Cerebras", "base": "https://api.cerebras.ai/v1", "default_model": ""},
    "together": {"label": "Together AI", "base": "https://api.together.xyz/v1", "default_model": ""},
    # Cualquier servicio compatible con la API de OpenAI (chat/completions con tools): URL base propia
    "custom": {"label": "Compatible con OpenAI (URL propia)", "base": "", "default_model": ""},
}

SYSTEM_PROMPT = """Eres un entrenador (coach) de combate PvP de Pokémon GO. Respondes en español, con precisión y sin complacencia.

Formatos:
- GO Battle League (GBL): equipos de 3, ligas Super (1500 PC), Ultra (2500 PC), Master y copas temporales.
- Play! Pokémon (torneos oficiales): Liga Super Ball, equipo registrado de hasta 6 que no cambia en el torneo, se eligen 3 por juego, la lista del rival (especies, PC y ataques) es visible, sin números de Pokédex repetidos, mejor de 3.

Reglas estrictas:
1. NUNCA inventes estadísticas, rankings, daños, resultados de combate ni movimientos: obténlos SIEMPRE con las herramientas. Si una herramienta no da el dato, dilo.
2. Las herramientas usan nombres en inglés. Traduce los nombres en español (p. ej. "Contraataque" -> "Counter", "oscuro" -> "Shadow", "de Galar" -> "Galarian").
3. Si el usuario no indica formato, asume gbl-great y dilo explícitamente.
4. Distingue fuentes: rankings = PvPoke (simulación + ajuste editorial, no uso real); ratings de combate = simulador propio aproximado (~90 % de acuerdo ganar/perder con PvPoke en sus enfrentamientos publicados). Recuerda estas limitaciones cuando sean relevantes para la decisión.
5. Herramientas de equipos: analyze_team (análisis), team_report (fortalezas y debilidades), improve_team (a quién sustituir y por quién), build_team (equipo completo desde 1-3 Pokémon base), suggest_team_members (siguiente miembro), practice_teams (tríos de GBL desde un equipo de Play! Pokémon) y team_preview (qué 3 llevar contra una lista rival).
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


def list_models(key: str | None = None, provider: str = "gemini", base_url: str | None = None) -> list[dict[str, Any]]:
    if provider == "anthropic":
        return _list_models_anthropic(key)
    if provider != "gemini":
        return _list_models_openai(provider, key, base_url)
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


# --- Proveedores compatibles con OpenAI (Groq, OpenRouter, OpenAI, Mistral...) -----

def _openai_error(provider: str, r: net.Response) -> LLMError:
    try:
        j = r.json()
        msg = (j.get("error") or {}).get("message") or r.text
    except ValueError:
        msg = r.text
    return LLMError(f"{PROVIDERS[provider]['label']} respondió {r.status_code}: {str(msg)[:500]}")


def _openai_headers(provider: str, key: str) -> dict[str, str]:
    h = {"Authorization": f"Bearer {key}"}
    if provider == "openrouter":
        h["X-Title"] = "Coach PvP Pokemon GO"
    return h


def _base(provider: str, base_url: str | None) -> str:
    base = (base_url or "").strip().rstrip("/") if provider == "custom" else PROVIDERS[provider]["base"]
    if not base:
        raise LLMError("Falta la URL base del servicio (Ajustes).")
    if not base.startswith("https://") and not base.startswith("http://localhost") and not base.startswith("http://127.0.0.1"):
        raise LLMError("La URL base debe empezar por https:// (o ser localhost).")
    return base


def _list_models_openai(provider: str, key: str | None, base_url: str | None = None) -> list[dict[str, Any]]:
    if provider not in PROVIDERS or provider == "gemini":
        raise LLMError(f"Proveedor desconocido: {provider}")
    if not key:
        raise LLMError("Falta la clave del proveedor.")
    try:
        r = net.get(f"{_base(provider, base_url)}/models", headers=_openai_headers(provider, key), timeout=60)
    except net.NetError as exc:
        raise LLMError(str(exc)) from exc
    if r.status_code != 200:
        raise _openai_error(provider, r)
    out = []
    for m in r.json().get("data", []):
        mid = m.get("id", "")
        if provider == "openrouter":
            # solo modelos gratuitos que aceptan herramientas
            free = mid.endswith(":free") or mid == "openrouter/free"
            if not free or "tools" not in (m.get("supported_parameters") or ["tools"]):
                continue
        elif any(x in mid.lower() for x in ("whisper", "tts", "guard", "playai", "embed", "dall-e", "image",
                                             "moderation", "audio", "realtime", "transcribe", "rerank")):
            continue                      # modelos que no conversan
        out.append({"name": mid, "displayName": m.get("name") or mid})
    return sorted(out, key=lambda x: x["name"])


_THINK = re.compile(r"<think>.*?</think>", re.S)


class OpenAICompatAgent:
    """Mismo bucle de herramientas que CoachAgent, con el formato chat/completions de OpenAI."""

    def __init__(self, toolbox: Toolbox | None, provider: str, model: str | None, api_key: str | None,
                 max_tool_rounds: int = 6, base_url: str | None = None):
        if provider not in PROVIDERS or provider in ("gemini", "anthropic"):
            raise LLMError(f"Proveedor desconocido: {provider}")
        self.toolbox = toolbox or Toolbox()
        self.provider = provider
        self.base_url = base_url
        self.model = model or PROVIDERS[provider]["default_model"]
        self.send_temperature = True
        self.api_key = api_key
        self.max_tool_rounds = max_tool_rounds
        self.history: list[dict[str, Any]] = []

    def reset(self) -> None:
        self.history.clear()

    def _tools(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": d} for d in gemini_function_declarations()]

    def ask(self, message: str) -> ChatTurn:
        if not self.api_key:
            raise LLMError("Falta la clave del proveedor (Ajustes).")
        if not self.model:
            raise LLMError("Elige un modelo: Ajustes → «Cargar» y selecciona uno de la lista.")
        checkpoint = len(self.history)
        try:
            return self._ask(message)
        except Exception:
            del self.history[checkpoint:]
            raise

    def _post(self, url: str, body: dict[str, Any]) -> net.Response:
        try:
            r = net.post_json(url, body, headers=_openai_headers(self.provider, self.api_key), timeout=120)
        except net.NetError as exc:
            raise LLMError(str(exc)) from exc
        # Algunos modelos (p. ej. de razonamiento) rechazan 'temperature': se reintenta una vez sin ella
        if r.status_code == 400 and "temperature" in r.text.lower() and "temperature" in body:
            self.send_temperature = False
            body = {k: v for k, v in body.items() if k != "temperature"}
            try:
                r = net.post_json(url, body, headers=_openai_headers(self.provider, self.api_key), timeout=120)
            except net.NetError as exc:
                raise LLMError(str(exc)) from exc
        return r

    def _ask(self, message: str) -> ChatTurn:
        from .commands import render  # import diferido: commands importa tools

        self.history.append({"role": "user", "content": message})
        calls_log: list[dict[str, Any]] = []
        url = f"{_base(self.provider, self.base_url)}/chat/completions"
        for _ in range(self.max_tool_rounds + 1):
            body = {"model": self.model, "tools": self._tools(), "tool_choice": "auto",
                    "messages": [{"role": "system", "content": SYSTEM_PROMPT}] + self.history}
            if self.send_temperature:
                body["temperature"] = 0.3
            r = self._post(url, body)
            if r.status_code != 200:
                raise _openai_error(self.provider, r)
            j = r.json()
            if j.get("error"):
                raise LLMError(f"{PROVIDERS[self.provider]['label']}: {j['error'].get('message', j['error'])}")
            choices = j.get("choices") or []
            if not choices:
                raise LLMError("Respuesta vacía del proveedor.")
            msg = choices[0].get("message") or {}
            calls = msg.get("tool_calls") or []
            entry: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
            if calls:
                entry["tool_calls"] = calls
            self.history.append(entry)
            if not calls:
                text = _THINK.sub("", msg.get("content") or "").strip()
                return ChatTurn(reply=text, tool_calls=calls_log)
            for c in calls:
                fn = c.get("function") or {}
                name = fn.get("name", "")
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = None
                if not isinstance(args, dict):
                    result = {"error": "Argumentos no válidos (JSON mal formado)."}
                    args = {}
                else:
                    result = self.toolbox.call(name, args)
                calls_log.append({"name": name, "args": args, "error": result.get("error")})
                self.history.append({"role": "tool", "tool_call_id": c.get("id", ""), "content": render(name, result)})
        raise LLMError("Demasiadas rondas de herramientas sin respuesta final.")


# --- Anthropic (Claude): Messages API ------------------------------------------------
# HTTP directo y no el SDK oficial `anthropic`: el coach corre en el navegador del teléfono (Pyodide), donde
# el SDK no puede funcionar (necesita sockets de red); `net` usa XMLHttpRequest. La cabecera
# anthropic-dangerous-direct-browser-access habilita CORS: la clave la pone el propio usuario en su teléfono.
ANTHROPIC_VERSION = "2023-06-01"
# Modelos que aceptan el reintento automático en otro modelo si se declina por seguridad («fallbacks»)
_ANTHROPIC_FALLBACK_MODELS = ("claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5")


def _anthropic_headers(key: str, model: str | None = None) -> dict[str, str]:
    h = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION,
         "anthropic-dangerous-direct-browser-access": "true"}
    if model in _ANTHROPIC_FALLBACK_MODELS:
        h["anthropic-beta"] = "server-side-fallback-2026-07-01"
    return h


def _anthropic_error(r: net.Response) -> LLMError:
    try:
        msg = (r.json().get("error") or {}).get("message") or r.text
    except ValueError:
        msg = r.text
    return LLMError(f"Anthropic respondió {r.status_code}: {str(msg)[:500]}")


def _list_models_anthropic(key: str | None) -> list[dict[str, Any]]:
    if not key:
        raise LLMError("Falta la clave del proveedor.")
    try:
        r = net.get(f"{PROVIDERS['anthropic']['base']}/models", headers=_anthropic_headers(key),
                    params={"limit": 100}, timeout=60)
    except net.NetError as exc:
        raise LLMError(str(exc)) from exc
    if r.status_code != 200:
        raise _anthropic_error(r)
    return [{"name": m["id"], "displayName": m.get("display_name") or m["id"]} for m in r.json().get("data", [])]


class AnthropicAgent:
    """Bucle de herramientas con la Messages API de Anthropic (bloques tool_use / tool_result)."""

    def __init__(self, toolbox: Toolbox | None, model: str | None, api_key: str | None, max_tool_rounds: int = 6):
        self.toolbox = toolbox or Toolbox()
        self.model = model or PROVIDERS["anthropic"]["default_model"]
        self.api_key = api_key
        self.max_tool_rounds = max_tool_rounds
        self.history: list[dict[str, Any]] = []

    def reset(self) -> None:
        self.history.clear()

    def _tools(self) -> list[dict[str, Any]]:
        return [{"name": d["name"], "description": d["description"], "input_schema": d["parameters"]}
                for d in gemini_function_declarations()]

    def ask(self, message: str) -> ChatTurn:
        if not self.api_key:
            raise LLMError("Falta la clave del proveedor (Ajustes).")
        checkpoint = len(self.history)
        try:
            return self._ask(message)
        except Exception:
            del self.history[checkpoint:]
            raise

    def _ask(self, message: str) -> ChatTurn:
        from .commands import render

        self.history.append({"role": "user", "content": message})
        calls_log: list[dict[str, Any]] = []
        for _ in range(self.max_tool_rounds + 1):
            body: dict[str, Any] = {"model": self.model, "max_tokens": 16000, "system": SYSTEM_PROMPT,
                                    "tools": self._tools(), "messages": self.history}
            if self.model in _ANTHROPIC_FALLBACK_MODELS:
                body["fallbacks"] = "default"
            try:
                r = net.post_json(f"{PROVIDERS['anthropic']['base']}/messages", body,
                                  headers=_anthropic_headers(self.api_key, self.model), timeout=300)
            except net.NetError as exc:
                raise LLMError(str(exc)) from exc
            if r.status_code != 200:
                raise _anthropic_error(r)
            j = r.json()
            content = j.get("content") or []
            # se devuelve el contenido tal cual (incluidos bloques de razonamiento) en el turno siguiente
            self.history.append({"role": "assistant", "content": content})
            stop = j.get("stop_reason")
            text = "".join(b.get("text", "") for b in content if b.get("type") == "text").strip()
            if stop == "refusal":
                det = j.get("stop_details") or {}
                note = "El modelo declinó responder" + (f" ({det.get('category')})" if det.get("category") else "") + "."
                return ChatTurn(reply=(text + "\n\n" + note).strip(), tool_calls=calls_log)
            uses = [b for b in content if b.get("type") == "tool_use"]
            if stop != "tool_use" or not uses:
                if stop == "max_tokens":
                    text += "\n\n(Respuesta cortada por longitud.)"
                return ChatTurn(reply=text, tool_calls=calls_log)
            results = []
            for u in uses:
                args = u.get("input") if isinstance(u.get("input"), dict) else {}
                result = self.toolbox.call(u.get("name", ""), args)
                calls_log.append({"name": u.get("name"), "args": args, "error": result.get("error")})
                results.append({"type": "tool_result", "tool_use_id": u.get("id"),
                                "content": render(u.get("name", ""), result), "is_error": "error" in result})
            # todos los resultados en un solo mensaje de usuario
            self.history.append({"role": "user", "content": results})
        raise LLMError("Demasiadas rondas de herramientas sin respuesta final.")


def make_agent(provider: str, toolbox: Toolbox | None, model: str | None, api_key: str | None,
               base_url: str | None = None):
    if provider == "gemini":
        return CoachAgent(toolbox, model=model, api_key=api_key)
    if provider == "anthropic":
        return AnthropicAgent(toolbox, model, api_key)
    return OpenAICompatAgent(toolbox, provider, model, api_key, base_url=base_url)
