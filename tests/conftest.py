from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "examples" / "demo_site"))

# entorno de CI/sandbox con Chromium preinstalado fuera de la caché de Playwright
if not os.environ.get("TRACKAUDIT_CHROMIUM_PATH") and Path("/opt/pw-browsers/chromium").exists():
    os.environ["TRACKAUDIT_CHROMIUM_PATH"] = "/opt/pw-browsers/chromium"


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def demo_url() -> str:
    import server  # examples/demo_site/server.py

    puerto = _puerto_libre()
    srv = server.arrancar(puerto)
    yield f"http://127.0.0.1:{puerto}"
    srv.shutdown()
