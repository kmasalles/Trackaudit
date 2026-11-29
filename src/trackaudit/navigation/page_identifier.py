"""Espera del identificador de página durante la navegación."""
from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable

from ..config.process import IdentificadorPagina
from ..modelos import DataLayerEvento
from ..validation.identifier import cumple_url, evaluar_identificador, template_a_regex

__all__ = ["esperar_identificador", "evaluar_identificador", "cumple_url", "template_a_regex"]


async def esperar_identificador(
    ident: IdentificadorPagina,
    obtener_url: Callable[[], str],
    obtener_eventos: Callable[[], list[DataLayerEvento]],
    obtener_estado: Callable[[], dict[str, Any]],
    drenar: Callable[[], Awaitable[None]],
    esperar_cambio: Callable[[float], Awaitable[None]],
    timeout_ms: int,
) -> tuple[bool, dict[str, Any]]:
    """Sondea hasta que se cumple el identificador o vence el timeout."""
    limite = time.monotonic() + timeout_ms / 1000
    detalle: dict[str, Any] = {}
    while True:
        await drenar()
        ok, detalle = evaluar_identificador(ident, obtener_url(), obtener_eventos(), obtener_estado())
        if ok:
            detalle["espera_ms"] = int(timeout_ms - max(0.0, limite - time.monotonic()) * 1000)
            return True, detalle
        restante = limite - time.monotonic()
        if restante <= 0:
            detalle["timeout_ms"] = timeout_ms
            return False, detalle
        await esperar_cambio(min(0.25, restante))
        await asyncio.sleep(0)
