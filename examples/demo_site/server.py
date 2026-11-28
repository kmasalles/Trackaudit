"""Web de demo para los ejemplos: tienda (4 pasos) y landing de lead gen (SPA).

    python examples/demo_site/server.py [--port 8765]

Las páginas hacen pushes reales al dataLayer y un "contenedor" de demo
(static/demo-tags.js) dispara hits a los endpoints reales de GA4, Meta, Google Ads,
LinkedIn y a un sGTM ficticio. Los ejemplos se ejecutan con
`navegador.bloquear_vendors: true`, así que esos hits se capturan pero no salen a Internet.
"""
from __future__ import annotations

import argparse
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

RAIZ = Path(__file__).parent / "static"

RUTAS = {
    "/": "home.html",
    "/carrito": "carrito.html",
    "/checkout": "checkout.html",
    "/pedido/confirmado": "confirmado.html",
    "/seguros/hogar": "seguros_hogar.html",
}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):  # type: ignore[no-untyped-def]
        super().__init__(*a, directory=str(RAIZ), **kw)

    def log_message(self, *args) -> None:  # silencioso
        pass

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path.rstrip("/") or "/"
        if path.startswith("/producto/"):
            self._html("producto.html")
        elif path in RUTAS:
            self._html(RUTAS[path])
        else:
            super().do_GET()

    def _html(self, nombre: str) -> None:
        cuerpo = (RAIZ / nombre).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)


def arrancar(port: int = 8765, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    """Arranca el servidor en un hilo (para tests y ejemplos)."""
    srv = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    print(f"Web de demo en http://127.0.0.1:{a.port}  (Ctrl+C para parar)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
