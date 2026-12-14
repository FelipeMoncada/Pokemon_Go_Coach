"""Interfaz web mínima (FastAPI). Pensada para uso local: no tiene autenticación."""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import config
from .agent import LLMError, make_agent
from .commands import run_command
from .tools import Toolbox

config.load_dotenv()
app = FastAPI(title="Pokémon GO PvP Coach")
_toolbox = Toolbox()
_sessions: dict = {}
_STATIC = Path(__file__).parent / "static"


class ChatIn(BaseModel):
    message: str
    session_id: str | None = None


@app.get("/")
def index():
    return FileResponse(_STATIC / "index.html")


@app.get("/api/status")
def status():
    return {"ai": bool(config.llm_api_key()), "provider": config.llm_provider(), "model": config.llm_model(),
            **_toolbox.data_status()}


@app.post("/api/chat")
def chat(body: ChatIn):
    sid = body.session_id or uuid.uuid4().hex
    msg = body.message.strip()
    if not msg:
        raise HTTPException(400, "Mensaje vacío")
    if msg.startswith("/") or not config.llm_api_key():
        return {"session_id": sid, "reply": run_command(_toolbox, msg),
                "mode": "commands", "tool_calls": []}
    agent = _sessions.get(sid)
    if agent is None:
        if len(_sessions) > 200:
            _sessions.pop(next(iter(_sessions)))
        agent = _sessions[sid] = make_agent(config.llm_provider(), _toolbox, config.llm_model(), config.llm_api_key(),
                                                config.llm_base_url())
    try:
        turn = agent.ask(msg)
    except LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"session_id": sid, "reply": turn.reply, "mode": "ai", "tool_calls": turn.tool_calls}
