"""CaptureBus: punto único donde llegan todos los eventos capturados.

Asigna a cada evento el paso activo en el momento de recibirlo y mantiene
el estado acumulado de cada data layer para que el identificador de página
pueda consultarlo mientras la navegación espera.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Callable

from ..modelos import DataLayerEvento, RequestCapturada, Sesion


class CaptureBus:
    def __init__(self, sesion: Sesion) -> None:
        self.sesion = sesion
        self.paso_actual: str | None = None
        self.estado_dl: dict[str, Any] = {}
        self._dl_seq = 0
        self._req_seq = 0
        self._cambio = asyncio.Event()
        self._oyentes: list[Callable[[Any], None]] = []

    # -- pasos ---------------------------------------------------------------------
    def iniciar_paso(self, paso_id: str) -> None:
        self.paso_actual = paso_id

    # -- data layer ------------------------------------------------------------------
    def registrar_dl(self, fuente: str, tipo: str, indice: int | None, ts: float, url: str,
                     datos: Any, estado: Any) -> DataLayerEvento:
        self._dl_seq += 1
        ev = DataLayerEvento(id=self._dl_seq, paso=self.paso_actual, fuente=fuente, indice=indice,
                             tipo=tipo, ts=ts, url=url, datos=datos, estado=estado)
        self.sesion.data_layer.append(ev)
        if estado is not None:
            self.estado_dl[fuente] = estado
        elif isinstance(datos, dict):
            self.estado_dl.setdefault(fuente, {}).update(datos)
        self._notificar(ev)
        return ev

    # -- red ---------------------------------------------------------------------------
    def nuevo_request_id(self) -> int:
        self._req_seq += 1
        return self._req_seq

    def registrar_request(self, req: RequestCapturada) -> None:
        if req.paso is None:
            req.paso = self.paso_actual
        self.sesion.requests.append(req)
        self._notificar(req)

    # -- espera de cambios ---------------------------------------------------------------
    def _notificar(self, obj: Any) -> None:
        self._cambio.set()
        for f in self._oyentes:
            try:
                f(obj)
            except Exception:  # pragma: no cover - un oyente nunca rompe la captura
                pass

    def suscribir(self, f: Callable[[Any], None]) -> None:
        self._oyentes.append(f)

    async def esperar_cambio(self, timeout: float) -> None:
        self._cambio.clear()
        try:
            await asyncio.wait_for(self._cambio.wait(), timeout)
        except asyncio.TimeoutError:
            pass

    @staticmethod
    def ahora_ms() -> float:
        return time.time() * 1000
