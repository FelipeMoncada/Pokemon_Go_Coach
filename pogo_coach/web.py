"""Interfaz web mínima (FastAPI). Pensada para uso local: no tiene autenticación."""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import config
from .agent import CoachAgent, LLMError
from .commands import run_command
from .tools import Toolbox

config.load_dotenv()
app = FastAPI(title="Pokémon GO PvP Coach")
_toolbox = Toolbox()
_sessions: dict[str, CoachAgent] = {}
_STATIC = Path(__file__).parent / "static"


class ChatIn(BaseModel):
    message: str
    session_id: str | None = None


@app.get("/")
def index():
    return FileResponse(_STATIC / "index.html")


@app.get("/api/status")
def status():
    return {"ai": bool(config.gemini_api_key()), "model": config.GEMINI_MODEL, **_toolbox.data_status()}


@app.post("/api/chat")
def chat(body: ChatIn):
    sid = body.session_id or uuid.uuid4().hex
    msg = body.message.strip()
    if not msg:
        raise HTTPException(400, "Mensaje vacío")
    if msg.startswith("/") or not config.gemini_api_key():
        return {"session_id": sid, "reply": run_command(_toolbox, msg if msg.startswith("/") else "/ayuda"),
                "mode": "commands", "tool_calls": []}
    agent = _sessions.get(sid)
    if agent is None:
        if len(_sessions) > 200:
            _sessions.pop(next(iter(_sessions)))
        agent = _sessions[sid] = CoachAgent(_toolbox)
    try:
        turn = agent.ask(msg)
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"session_id": sid, "reply": turn.reply, "mode": "ai", "tool_calls": turn.tool_calls}
