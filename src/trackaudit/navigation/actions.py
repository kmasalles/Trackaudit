"""Acciones de navegación entre pasos."""
from __future__ import annotations

import random
import re
import string
from typing import Any

from playwright.async_api import Frame, Locator, Page

from ..config.process import Accion

_FAKER = re.compile(r"\$\{faker\.([a-z_]+)\}")


def _faker(tipo: str) -> str:
    rnd = "".join(random.choices(string.ascii_lowercase + string.digits, k=8))
    return {
        "email": f"qa+{rnd}@example.com",
        "nombre": "QA Trackaudit",
        "telefono": "6" + "".join(random.choices(string.digits, k=8)),
        "texto": f"trackaudit-{rnd}",
        "numero": str(random.randint(1, 9999)),
    }.get(tipo, rnd)


def expandir(valor: str | None) -> str | None:
    if valor is None:
        return None
    return _FAKER.sub(lambda m: _faker(m.group(1)), valor)


def _raiz(page: Page, accion: Accion) -> Page | Frame | Any:
    if accion.iframe:
        return page.frame_locator(accion.iframe)
    return page


def _loc(page: Page, accion: Accion, selector: str) -> Locator:
    loc = _raiz(page, accion).locator(selector)
    if accion.nth is not None:
        return loc.nth(accion.nth)
    return loc.first


async def ejecutar_accion(page: Page, accion: Accion, timeout_ms: int, timeout_nav_ms: int) -> Page:
    """Ejecuta la acción y devuelve la página sobre la que sigue el proceso (puede ser un popup)."""
    t = accion.tipo
    if t == "goto":
        await page.goto(expandir(accion.url) or "", wait_until="commit", timeout=timeout_nav_ms)
        return page
    if t == "click":
        loc = _loc(page, accion, accion.selector or "")
        if accion.abre_popup:
            async with page.expect_popup(timeout=timeout_ms) as info:
                await loc.click(timeout=timeout_ms)
            nueva = await info.value
            try:
                await nueva.wait_for_load_state("domcontentloaded", timeout=timeout_nav_ms)
            except Exception:
                pass
            return nueva
        await loc.click(timeout=timeout_ms)
        return page
    if t == "rellenar":
        for selector, valor in (accion.campos or {}).items():
            await _loc(page, accion, selector).fill(expandir(str(valor)) or "", timeout=timeout_ms)
        return page
    if t == "seleccionar":
        await _loc(page, accion, accion.selector or "").select_option(expandir(accion.valor), timeout=timeout_ms)
        return page
    if t == "enviar":
        loc = _loc(page, accion, accion.selector or "")
        es_form = await loc.evaluate("el => el.tagName === 'FORM'", timeout=timeout_ms)
        if es_form:
            # requestSubmit dispara los handlers de submit igual que un usuario
            await loc.evaluate("f => (f.requestSubmit ? f.requestSubmit() : f.submit())")
        else:
            await loc.click(timeout=timeout_ms)
        return page
    if t == "tecla":
        if accion.selector:
            await _loc(page, accion, accion.selector).press(accion.tecla or "Enter", timeout=timeout_ms)
        else:
            await page.keyboard.press(accion.tecla or "Enter")
        return page
    if t == "esperar":
        if accion.selector:
            await _loc(page, accion, accion.selector).wait_for(state="visible", timeout=timeout_ms)
        if accion.ms:
            await page.wait_for_timeout(accion.ms)
        return page
    if t == "scroll":
        if accion.selector:
            await _loc(page, accion, accion.selector).scroll_into_view_if_needed(timeout=timeout_ms)
        else:
            await page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
        await page.wait_for_timeout(300)
        return page
    if t == "js":
        await page.evaluate(accion.codigo or "")
        return page
    raise ValueError(f"acción desconocida: {t}")
