"""Línea de comandos: python -m pogo_coach <subcomando>."""
from __future__ import annotations

import argparse
import json
import sys

from . import config, data
from .commands import HELP, run_command


def _chat(args) -> int:
    from .agent import PROVIDERS, LLMError, make_agent
    from .tools import Toolbox

    tb = Toolbox()
    provider = args.provider or config.llm_provider()
    if provider not in PROVIDERS:
        print(f"Proveedor desconocido: {provider}. Opciones: {', '.join(PROVIDERS)}")
        return 2
    agent = make_agent(provider, tb, args.model or config.llm_model(provider), config.llm_api_key(provider),
                       config.llm_base_url())
    use_ai = bool(agent.api_key) and not args.no_ai
    print(f"Coach PvP de Pokémon GO — {f'IA: {provider} / {agent.model}' if use_ai else 'modo gratis sin IA'}")
    print("Pregunte en español (p. ej. «analiza mi equipo: Medicham, Azumarill, Registeel»); /ayuda para los comandos,"
          " /reiniciar para borrar la conversación, /salir para terminar.\n")
    while True:
        try:
            line = input("tú> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not line:
            continue
        if line in ("/salir", "/exit", "/quit"):
            return 0
        if line == "/reiniciar":
            agent.reset()
            print("(conversación reiniciada)")
            continue
        if line.startswith("/") or not use_ai:
            print(run_command(tb, line))
            continue
        try:
            turn = agent.ask(line)
        except LLMError as exc:
            print(f"[error IA] {exc}")
            continue
        if args.verbose and turn.tool_calls:
            for c in turn.tool_calls:
                print(f"  · {c['name']}({json.dumps(c['args'], ensure_ascii=False)})" + (f" -> error: {c['error']}" if c['error'] else ""))
        print(f"coach> {turn.reply}\n")


def main(argv: list[str] | None = None) -> int:
    config.load_dotenv()
    p = argparse.ArgumentParser(prog="pogo_coach", description="Coach PvP de Pokémon GO (GBL y Play! Pokémon)")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("chat", help="chat interactivo (IA si hay GEMINI_API_KEY)")
    s.add_argument("--provider", default=None, help="gemini, anthropic, groq, openrouter, openai, mistral, deepseek, xai, cerebras, together o custom (LLM_BASE_URL)")
    s.add_argument("--model", default=None)
    s.add_argument("--no-ai", action="store_true")
    s.add_argument("-v", "--verbose", action="store_true", help="mostrar llamadas a herramientas")
    s = sub.add_parser("update", help="descargar datos actuales de PvPoke")
    s.add_argument("--cup", action="append", help="copa:pc adicional (repetible)")
    sub.add_parser("status", help="estado de los datos")
    s = sub.add_parser("models", help="modelos disponibles con su clave")
    s.add_argument("--provider", default=None)
    s = sub.add_parser("serve", help="interfaz web de chat")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s = sub.add_parser("cmd", help="ejecutar un comando del modo sin IA, p. ej.: cmd /top gbl-great 10")
    s.add_argument("line", nargs=argparse.REMAINDER)
    args = p.parse_args(argv)

    if args.cmd == "update":
        from .analysis import BASE_FORMATS
        extra = [(f.rankings_cup, f.cp) for f in BASE_FORMATS.values()]
        extra += [(c.split(":")[0], int(c.split(":")[1])) for c in (args.cup or [])]
        res = data.update_all(extra)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 1 if res["failed"] else 0
    if args.cmd == "status":
        from .tools import Toolbox
        print(json.dumps(Toolbox().data_status(), ensure_ascii=False, indent=1))
        return 0
    if args.cmd == "models":
        from .agent import LLMError, list_models
        try:
            prov = args.provider or config.llm_provider()
            for m in list_models(config.llm_api_key(prov), prov, config.llm_base_url()):
                print(f"{m['name']:<45} {m['displayName'] or ''}")
        except LLMError as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    if args.cmd == "serve":
        import uvicorn
        from .web import app
        uvicorn.run(app, host=args.host, port=args.port)
        return 0
    if args.cmd == "cmd":
        from .tools import Toolbox
        print(run_command(Toolbox(), " ".join(args.line)))
        return 0
    if args.cmd == "chat" or args.cmd is None:
        if args.cmd is None:
            args = p.parse_args(["chat"])
        return _chat(args)
    print(HELP)
    return 0
