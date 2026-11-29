"""Captura del data layer: init script + binding expuesto + drenado del buffer."""
from __future__ import annotations

import json
from importlib import resources
from typing import Any

from playwright.async_api import BrowserContext, Page

from ..config.process import DataLayerDef
from .bus import CaptureBus

BINDING = "__ta_emit"


def construir_init_script(data_layers: list[DataLayerDef], poll_ms: int = 250) -> str:
    plantilla = resources.files("trackaudit.capture").joinpath("init_script.js").read_text(encoding="utf-8")
    cfg = {"dataLayers": [d.model_dump() for d in data_layers], "pollMs": poll_ms}
    return plantilla.replace("__TA_CONFIG__", json.dumps(cfg))


class DataLayerCollector:
    """Instala el init script en el contexto y vuelca cada push al CaptureBus."""

    def __init__(self, bus: CaptureBus, data_layers: list[DataLayerDef], solo_frame_principal: bool = True) -> None:
        self.bus = bus
        self.data_layers = data_layers
        self.solo_frame_principal = solo_frame_principal
        self._vistos: set[tuple[str, int]] = set()

    async def instalar(self, context: BrowserContext) -> None:
        # la binding se expone ANTES del init script para que exista desde el primer push
        await context.expose_binding(BINDING, self._on_binding)
        await context.add_init_script(script=construir_init_script(self.data_layers))

    async def _on_binding(self, source: dict[str, Any], payload: str) -> None:
        frame = source.get("frame")
        self._procesar(payload, getattr(frame, "url", None))

    def _procesar(self, payload: str, frame_url: str | None = None) -> None:
        try:
            rec = json.loads(payload)
        except (TypeError, json.JSONDecodeError):
            return
        if self.solo_frame_principal and rec.get("top") is False:
            return
        # clave anti-duplicado: la misma página no emite dos veces el mismo seq
        clave = (f"{rec.get('url')}|{rec.get('ts')}|{rec.get('fuente')}|{rec.get('indice')}", rec.get("seq", -1))
        if clave in self._vistos:
            return
        self._vistos.add(clave)
        self.bus.registrar_dl(
            fuente=rec.get("fuente", "?"), tipo=rec.get("tipo", "push"), indice=rec.get("indice"),
            ts=float(rec.get("ts") or self.bus.ahora_ms()), url=rec.get("url", frame_url or ""),
            datos=rec.get("datos"), estado=rec.get("estado"),
        )

    async def drenar(self, page: Page) -> None:
        """Recoge pushes que quedaron en el buffer (binding aún no disponible)."""
        try:
            pendientes = await page.evaluate("() => (window.__ta_buffer ? window.__ta_buffer.splice(0) : [])")
        except Exception:
            return
        for p in pendientes or []:
            self._procesar(p)

    async def estado_actual(self, page: Page) -> dict[str, Any]:
        """Lee el estado acumulado directamente de la página (útil para ámbito 'estado')."""
        return dict(self.bus.estado_dl)
