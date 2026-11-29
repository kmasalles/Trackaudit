"""Motor de navegación: ejecuta el proceso paso a paso mientras la captura registra todo."""
from __future__ import annotations

import asyncio
import base64
import os
import time
import uuid
from datetime import datetime
from typing import Any

from playwright.async_api import Browser, BrowserContext, Page, Route, async_playwright

from ..capture import CaptureBus, DataLayerCollector, NetworkCollector
from ..capture.cookies import snapshot_cookies
from ..config.checks import RunConfig
from ..config.process import Paso, Proceso
from ..modelos import Estado, PasoEjecutado, Sesion
from ..vendors import Catalogo
from .actions import ejecutar_accion, expandir
from .guards import ConsentGuard, instalar_dialogos
from .page_identifier import esperar_identificador

ARGS_CHROMIUM = [
    # todos los iframes en el mismo proceso: la sesión CDP de la página ve también su red
    "--disable-features=IsolateOrigins,site-per-process",
    "--disable-site-isolation-trials",
]


def ruta_chromium(proceso: Proceso) -> str | None:
    return proceso.navegador.ejecutable or os.environ.get("TRACKAUDIT_CHROMIUM_PATH") or None


class Runner:
    def __init__(self, proceso: Proceso, run: RunConfig | None = None, catalogo: Catalogo | None = None,
                 headless: bool | None = None, log: Any = None) -> None:
        self.proceso = proceso
        self.run = run or RunConfig()
        self.catalogo = catalogo or Catalogo(self.run.vendors_custom)
        self.headless = proceso.navegador.headless if headless is None else headless
        self.log = log or (lambda *_: None)
        self.dialogos: list[str] = []

    # ---------------------------------------------------------------------------------
    async def ejecutar(self) -> Sesion:
        run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        sesion = Sesion(run_id=run_id, proceso=self.proceso.nombre, inicio=time.time() * 1000)
        bus = CaptureBus(sesion)
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=self.headless, executable_path=ruta_chromium(self.proceso), args=ARGS_CHROMIUM,
            )
            sesion.navegador = f"Chromium {browser.version}"
            try:
                context = await self._contexto(pw, browser)
                dl = DataLayerCollector(bus, self.proceso.data_layers)
                await dl.instalar(context)
                red = NetworkCollector(bus, self.catalogo, self.run.captura.ignorar_dominios)
                if self.proceso.navegador.bloquear_vendors:
                    await context.route("**/*", self._bloquear)
                page = await context.new_page()
                await red.instalar(context, page)
                instalar_dialogos(page, self.proceso.dialogos, self.dialogos)
                context.on("page", lambda p: instalar_dialogos(p, self.proceso.dialogos, self.dialogos))
                consent = ConsentGuard(self.proceso.consentimiento)

                abortar = False
                for i, paso in enumerate(self.proceso.pasos):
                    if abortar:
                        sesion.pasos.append(PasoEjecutado(id=paso.id, nombre=paso.nombre_paso,
                                                          estado=Estado.NO_EJECUTADO.value,
                                                          error="no ejecutado: falló un paso anterior"))
                        continue
                    page, pe = await self._paso(i, paso, page, context, bus, dl, consent)
                    sesion.pasos.append(pe)
                    self.log(pe)
                    if pe.estado == Estado.ERROR_DE_NAVEGACION.value and not paso.continuar_si_falla:
                        abortar = True
                await red.cerrar()
                await dl.drenar(page)
            finally:
                await browser.close()
        sesion.fin = time.time() * 1000
        return sesion

    # ---------------------------------------------------------------------------------
    async def _contexto(self, pw: Any, browser: Browser) -> BrowserContext:
        nav = self.proceso.navegador
        opts: dict[str, Any] = {}
        if nav.dispositivo:
            opts.update(pw.devices[nav.dispositivo])
        else:
            opts["viewport"] = {"width": nav.viewport.width, "height": nav.viewport.height}
        if nav.user_agent:
            opts["user_agent"] = nav.user_agent
        if nav.locale:
            opts["locale"] = nav.locale
        if nav.timezone:
            opts["timezone_id"] = nav.timezone
        if nav.headers_extra:
            opts["extra_http_headers"] = nav.headers_extra
        if nav.basic_auth:
            opts["http_credentials"] = {"username": nav.basic_auth.get("usuario", nav.basic_auth.get("username", "")),
                                        "password": nav.basic_auth.get("password", "")}
        opts["ignore_https_errors"] = True
        context = await browser.new_context(**opts)
        if nav.cookies_iniciales:
            await context.add_cookies(nav.cookies_iniciales)  # type: ignore[arg-type]
        context.set_default_timeout(self.proceso.timeouts.accion_ms)
        context.set_default_navigation_timeout(self.proceso.timeouts.navegacion_ms)
        return context

    async def _bloquear(self, route: Route) -> None:
        req = route.request
        firma = self.catalogo.identificar(req.url, req.method, req.post_data)
        if firma is not None and firma.categoria not in ("tag_manager", "cmp"):
            await route.fulfill(status=204, body="")
        else:
            await route.continue_()

    # ---------------------------------------------------------------------------------
    async def _paso(self, i: int, paso: Paso, page: Page, context: BrowserContext, bus: CaptureBus,
                    dl: DataLayerCollector, consent: ConsentGuard) -> tuple[Page, PasoEjecutado]:
        t = self.proceso.timeouts
        nav_ms = paso.timeouts.navegacion_ms or t.navegacion_ms
        acc_ms = paso.timeouts.accion_ms or t.accion_ms
        ident_ms = paso.timeouts.identificador_ms or t.identificador_ms
        settle = paso.settle_ms if paso.settle_ms is not None else self.proceso.settle_ms

        pe = PasoEjecutado(id=paso.id, nombre=paso.nombre_paso, inicio=time.time() * 1000)
        bus.iniciar_paso(paso.id)
        intentos = paso.reintentos + 1
        ok, detalle, error = False, {}, None
        for intento in range(intentos):
            error = None
            try:
                if paso.url_inicial:
                    await page.goto(expandir(paso.url_inicial) or "",
                                    wait_until="commit" if paso.spa else "domcontentloaded", timeout=nav_ms)
                await consent.intentar(page, primer_intento=(i == 0 and intento == 0))
                if consent.ts and pe.consentimiento_ts is None and consent.ts >= pe.inicio:
                    pe.consentimiento_ts = consent.ts
                for accion in paso.acciones:
                    page = await ejecutar_accion(page, accion, acc_ms, nav_ms)
                    if consent.hecho is False:
                        await consent.intentar(page, primer_intento=False)
                        if consent.ts and pe.consentimiento_ts is None:
                            pe.consentimiento_ts = consent.ts
                if not paso.spa:
                    try:
                        await page.wait_for_load_state("load", timeout=nav_ms)
                    except Exception:
                        pass  # la espera del identificador decide
            except Exception as e:
                error = f"{type(e).__name__}: {str(e).splitlines()[0][:300]}"

            pagina = page

            async def drenar() -> None:
                await dl.drenar(pagina)

            ok, detalle = await esperar_identificador(
                paso.identificador_pagina,
                obtener_url=lambda: pagina.url,
                obtener_eventos=lambda: [e for e in bus.sesion.data_layer if e.paso == paso.id],
                obtener_estado=lambda: bus.estado_dl,
                drenar=drenar,
                esperar_cambio=bus.esperar_cambio,
                timeout_ms=ident_ms if error is None else min(ident_ms, 3000),
            )
            if ok:
                break
            if intento + 1 < intentos:
                self.log(f"reintentando paso {paso.id} ({intento + 2}/{intentos})")

        if ok:
            await asyncio.sleep(settle / 1000)
            await dl.drenar(page)
        pe.identificador = detalle
        pe.url_final = page.url
        pe.cookies = await snapshot_cookies(context)
        pe.dl_estado_final = {k: v for k, v in bus.estado_dl.items()}
        if consent.error and i == 0:
            detalle["consentimiento"] = consent.error
        if not ok:
            pe.estado = Estado.ERROR_DE_NAVEGACION.value
            motivo = "no se cumplió el identificador de página"
            pe.error = f"{motivo} en {ident_ms} ms" + (f" ({error})" if error else "")
        if self.run.captura.screenshot == "por_paso" or (self.run.captura.screenshot == "solo_errores" and not ok):
            try:
                pe.screenshot = base64.b64encode(await page.screenshot(type="jpeg", quality=60)).decode()
            except Exception:
                pass
        pe.fin = time.time() * 1000
        return page, pe

