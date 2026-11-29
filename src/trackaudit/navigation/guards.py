"""Guards: banner de consentimiento y diálogos JS."""
from __future__ import annotations

import time

from playwright.async_api import Dialog, Page

from ..config.process import Consentimiento


class ConsentGuard:
    def __init__(self, cfg: Consentimiento) -> None:
        self.cfg = cfg
        self.hecho = cfg.accion == "ninguna"
        self.ts: float | None = None
        self.error: str | None = None

    async def intentar(self, page: Page, primer_intento: bool) -> None:
        """Busca el banner y hace click. En el primer intento espera hasta timeout_ms."""
        if self.hecho:
            return
        selector = self.cfg.selector_aceptar if self.cfg.accion == "aceptar" else self.cfg.selector_rechazar
        raiz = page.frame_locator(self.cfg.iframe) if self.cfg.iframe else page
        loc = raiz.locator(selector or "").first
        try:
            espera = self.cfg.timeout_ms if primer_intento else 500
            await loc.wait_for(state="visible", timeout=espera)
        except Exception:
            if primer_intento and not self.cfg.opcional:
                self.error = f"no apareció el banner de consentimiento ({selector})"
            return
        try:
            self.ts = time.time() * 1000
            await loc.click(timeout=self.cfg.timeout_ms)
            self.hecho = True
        except Exception as e:
            self.error = f"no se pudo hacer click en el banner: {e}"


def instalar_dialogos(page: Page, politica: str, registro: list[str]) -> None:
    async def _on(d: Dialog) -> None:
        registro.append(f"{d.type}: {d.message}")
        if politica == "cancelar" or politica == "fallar":
            await d.dismiss()
        else:
            await d.accept()

    page.on("dialog", _on)
