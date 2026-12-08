"""HTTP mínimo con dos backends: ``requests`` (escritorio) y XMLHttpRequest síncrono (navegador).

En el navegador el paquete corre con Pyodide dentro de un Web Worker, donde las
peticiones XHR síncronas están permitidas. Así el resto del código sigue siendo
síncrono y es idéntico en ambos entornos.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

IN_BROWSER = sys.platform == "emscripten"


class NetError(RuntimeError):
    pass


@dataclass
class Response:
    status_code: int
    text: str

    def json(self) -> Any:
        return json.loads(self.text)


def _with_params(url: str, params: dict[str, Any] | None) -> str:
    if not params:
        return url
    return url + ("&" if "?" in url else "?") + urlencode(params)


def _xhr(method: str, url: str, headers: dict[str, str] | None, body: str | None) -> Response:
    import js  # type: ignore[import-not-found]  # solo existe en Pyodide

    xhr = js.XMLHttpRequest.new()
    try:
        xhr.open(method, url, False)  # síncrono: válido dentro de un Web Worker
        for k, v in (headers or {}).items():
            xhr.setRequestHeader(k, v)
        xhr.send(body)
    except Exception as exc:  # errores de red/CORS llegan como excepción JS
        raise NetError(f"Fallo de red en {url}: {exc}") from exc
    if xhr.status == 0:
        raise NetError(f"Fallo de red en {url} (sin respuesta; ¿sin conexión?)")
    return Response(int(xhr.status), str(xhr.responseText))


def get(url: str, headers: dict[str, str] | None = None, params: dict[str, Any] | None = None,
        timeout: float = 60) -> Response:
    url = _with_params(url, params)
    if IN_BROWSER:
        return _xhr("GET", url, headers, None)
    import requests
    try:
        r = requests.get(url, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        raise NetError(f"Fallo de red en {url}: {exc}") from exc
    return Response(r.status_code, r.text)


def post_json(url: str, payload: Any, headers: dict[str, str] | None = None, timeout: float = 120) -> Response:
    h = {"Content-Type": "application/json", **(headers or {})}
    body = json.dumps(payload, ensure_ascii=False)
    if IN_BROWSER:
        return _xhr("POST", url, h, body)
    import requests
    try:
        r = requests.post(url, data=body.encode("utf-8"), headers=h, timeout=timeout)
    except requests.RequestException as exc:
        raise NetError(f"Fallo de red en {url}: {exc}") from exc
    return Response(r.status_code, r.text)
