"""Captura de red a nivel CDP (Network.requestWillBeSent / responseReceived / loadingFailed).

Se abre una sesión CDP por página (incluidos popups). Chromium se lanza con
site isolation desactivado (ver navigation.runner) para que las requests de
iframes de terceros pasen por la misma sesión. Así se ven beacons
(sendBeacon -> tipo "Ping"), píxeles de imagen, XHR/fetch y scripts.
"""
from __future__ import annotations

import asyncio
import re
from typing import TYPE_CHECKING, Any

from playwright.async_api import BrowserContext, CDPSession, Page

from ..modelos import RequestCapturada
from .bus import CaptureBus

if TYPE_CHECKING:  # pragma: no cover
    from ..vendors.catalog import Catalogo

HEADERS_RELEVANTES = {"content-type", "referer", "origin", "user-agent", "x-forwarded-for"}


class NetworkCollector:
    def __init__(self, bus: CaptureBus, catalogo: "Catalogo", ignorar_dominios: list[str] | None = None,
                 guardar_headers_cookie: bool = False) -> None:
        self.bus = bus
        self.catalogo = catalogo
        self.ignorar = [re.compile(p) for p in (ignorar_dominios or [])]
        self.guardar_cookie = guardar_headers_cookie
        self._sesiones: list[CDPSession] = []
        self._por_cdp_id: dict[str, RequestCapturada] = {}
        self._pendientes: set[asyncio.Task[Any]] = set()

    async def instalar(self, context: BrowserContext, page: Page) -> None:
        await self.adjuntar(context, page)
        context.on("page", lambda p: self._spawn(self.adjuntar(context, p)))

    async def adjuntar(self, context: BrowserContext, page: Page) -> None:
        cdp = await context.new_cdp_session(page)
        cdp.on("Network.requestWillBeSent", lambda e: self._on_request(cdp, e))
        cdp.on("Network.responseReceived", self._on_response)
        cdp.on("Network.loadingFailed", self._on_failed)
        await cdp.send("Network.enable", {"maxPostDataSize": 65536})
        self._sesiones.append(cdp)

    # -- eventos CDP ---------------------------------------------------------------------
    def _on_request(self, cdp: CDPSession, e: dict[str, Any]) -> None:
        req = e.get("request", {})
        url: str = req.get("url", "")
        if url.startswith(("data:", "blob:", "chrome-extension:")):
            return
        host = re.sub(r"^[a-z]+://([^/:]+).*$", r"\1", url)
        if any(p.search(host) for p in self.ignorar):
            return
        headers = {k.lower(): v for k, v in (req.get("headers") or {}).items()}
        rel = {k: v for k, v in headers.items() if k in HEADERS_RELEVANTES or (self.guardar_cookie and k == "cookie")}
        wall = e.get("wallTime")
        rc = RequestCapturada(
            id=self.bus.nuevo_request_id(),
            paso=self.bus.paso_actual,
            cdp_id=e.get("requestId", ""),
            ts=float(wall) * 1000 if wall else self.bus.ahora_ms(),
            url=url,
            metodo=req.get("method", "GET"),
            tipo_recurso=e.get("type"),
            headers=rel,
            post_data=req.get("postData") or _post_data_entries(req),
            frame_url=(e.get("documentURL") or None),
        )
        self._por_cdp_id[rc.cdp_id] = rc
        if req.get("hasPostData") and not rc.post_data:
            self._spawn(self._completar_post_data(cdp, rc))
        else:
            self._registrar(rc)

    async def _completar_post_data(self, cdp: CDPSession, rc: RequestCapturada) -> None:
        try:
            r = await cdp.send("Network.getRequestPostData", {"requestId": rc.cdp_id})
            rc.post_data = r.get("postData")
        except Exception:
            pass
        self._registrar(rc)

    def _registrar(self, rc: RequestCapturada) -> None:
        try:
            self.catalogo.clasificar(rc)
        except Exception as ex:  # un decoder roto no debe perder la request
            rc.fallo = f"error decodificando: {ex}"
        self.bus.registrar_request(rc)

    def _on_response(self, e: dict[str, Any]) -> None:
        rc = self._por_cdp_id.get(e.get("requestId", ""))
        if rc is not None:
            rc.status = (e.get("response") or {}).get("status")

    def _on_failed(self, e: dict[str, Any]) -> None:
        rc = self._por_cdp_id.get(e.get("requestId", ""))
        if rc is not None:
            motivo = e.get("blockedReason") or e.get("errorText") or "fallo"
            if e.get("canceled"):
                motivo = f"cancelada ({motivo})"
            rc.fallo = motivo

    # -- utilidades ----------------------------------------------------------------------
    def _spawn(self, coro: Any) -> None:
        t = asyncio.ensure_future(coro)
        self._pendientes.add(t)
        t.add_done_callback(self._pendientes.discard)

    async def esperar_pendientes(self) -> None:
        if self._pendientes:
            await asyncio.gather(*list(self._pendientes), return_exceptions=True)

    async def cerrar(self) -> None:
        await self.esperar_pendientes()
        for s in self._sesiones:
            try:
                await s.detach()
            except Exception:
                pass


def _post_data_entries(req: dict[str, Any]) -> str | None:
    entries = req.get("postDataEntries")
    if not entries:
        return None
    import base64

    partes = []
    for ent in entries:
        b = ent.get("bytes")
        if b:
            try:
                partes.append(base64.b64decode(b).decode("utf-8", "replace"))
            except Exception:
                pass
    return "".join(partes) or None
