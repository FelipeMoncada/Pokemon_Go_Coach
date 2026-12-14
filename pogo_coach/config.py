"""Configuración central: rutas, URLs de datos y variables de entorno."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = Path(os.environ.get("POGO_CACHE_DIR", PROJECT_ROOT / "data" / "cache"))

# Fuente de datos: repositorio público de PvPoke (licencia MIT).
PVPOKE_REPO = "pvpoke/pvpoke"
PVPOKE_BRANCH = os.environ.get("PVPOKE_BRANCH", "master")
PVPOKE_RAW = f"https://raw.githubusercontent.com/{PVPOKE_REPO}/{PVPOKE_BRANCH}/src/data"
PVPOKE_COMMITS_API = f"https://api.github.com/repos/{PVPOKE_REPO}/commits/{PVPOKE_BRANCH}"

CACHE_TTL_HOURS = float(os.environ.get("POGO_CACHE_TTL_HOURS", "24"))

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")


def gemini_api_key() -> str | None:
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")


def llm_provider() -> str:
    """Proveedor de IA para CLI/servidor: gemini, groq u openrouter (variable LLM_PROVIDER)."""
    return os.environ.get("LLM_PROVIDER", "gemini").strip().lower()


def llm_api_key(provider: str | None = None) -> str | None:
    provider = provider or llm_provider()
    if provider == "gemini":
        return gemini_api_key()
    return os.environ.get(f"{provider.upper()}_API_KEY")


def llm_base_url() -> str | None:
    """URL base para el proveedor «custom» (cualquier API compatible con OpenAI)."""
    return os.environ.get("LLM_BASE_URL") or None


def llm_model(provider: str | None = None) -> str | None:
    provider = provider or llm_provider()
    return GEMINI_MODEL if provider == "gemini" else os.environ.get("LLM_MODEL") or None


def load_dotenv(path: Path | None = None) -> None:
    """Carga un archivo .env simple (CLAVE=valor) sin sobrescribir variables ya definidas."""
    path = path or PROJECT_ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if value and key not in os.environ:
            os.environ[key] = value
    global GEMINI_MODEL
    GEMINI_MODEL = os.environ.get("GEMINI_MODEL", GEMINI_MODEL)
