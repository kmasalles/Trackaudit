"""Esquema 1: definición del proceso (pasos, acciones e identificadores de página)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Viewport(_Base):
    width: int = 1366
    height: int = 900


class Navegador(_Base):
    headless: bool = True
    viewport: Viewport = Field(default_factory=Viewport)
    dispositivo: str | None = None
    user_agent: str | None = None
    locale: str | None = None
    timezone: str | None = None
    headers_extra: dict[str, str] = Field(default_factory=dict)
    cookies_iniciales: list[dict[str, Any]] = Field(default_factory=list)
    basic_auth: dict[str, str] | None = None
    ejecutable: str | None = None  # ruta a Chromium; también env TRACKAUDIT_CHROMIUM_PATH
    bloquear_vendors: bool = False  # responde 204 a los vendors en vez de dejarlos salir


class Timeouts(_Base):
    navegacion_ms: int = 30000
    identificador_ms: int = 15000
    accion_ms: int = 10000


class TimeoutsPaso(_Base):
    navegacion_ms: int | None = None
    identificador_ms: int | None = None
    accion_ms: int | None = None


class DataLayerDef(_Base):
    nombre: str = "dataLayer"
    tipo: Literal["gtm", "adobe_cdl", "objeto", "array_custom"] = "gtm"


class Consentimiento(_Base):
    accion: Literal["aceptar", "rechazar", "ninguna"] = "ninguna"
    selector_aceptar: str | None = None
    selector_rechazar: str | None = None
    opcional: bool = True
    iframe: str | None = None
    timeout_ms: int = 5000

    @model_validator(mode="after")
    def _selector(self) -> "Consentimiento":
        if self.accion == "aceptar" and not self.selector_aceptar:
            raise ValueError("consentimiento.accion=aceptar requiere selector_aceptar")
        if self.accion == "rechazar" and not self.selector_rechazar:
            raise ValueError("consentimiento.accion=rechazar requiere selector_rechazar")
        return self


class Accion(_Base):
    tipo: Literal["goto", "click", "rellenar", "seleccionar", "enviar", "tecla", "esperar", "scroll", "js"]
    url: str | None = None
    selector: str | None = None
    nth: int | None = None
    iframe: str | None = None
    abre_popup: bool = False
    campos: dict[str, str] | None = None
    valor: str | None = None
    tecla: str | None = None
    ms: int | None = None
    hasta: Literal["final"] | None = None
    codigo: str | None = None

    @model_validator(mode="after")
    def _params(self) -> "Accion":
        req = {
            "goto": ["url"],
            "click": ["selector"],
            "rellenar": ["campos"],
            "seleccionar": ["selector", "valor"],
            "enviar": ["selector"],
            "tecla": ["tecla"],
            "js": ["codigo"],
        }.get(self.tipo, [])
        faltan = [c for c in req if getattr(self, c) in (None, {}, "")]
        if faltan:
            raise ValueError(f"la acción '{self.tipo}' requiere: {', '.join(faltan)}")
        if self.tipo == "esperar" and self.selector is None and self.ms is None:
            raise ValueError("la acción 'esperar' requiere selector o ms")
        return self


class IdentificadorUrl(_Base):
    regex: str | None = None
    template: str | None = None
    incluir_query: bool = False

    @model_validator(mode="after")
    def _uno(self) -> "IdentificadorUrl":
        if not (self.regex or self.template):
            raise ValueError("identificador_pagina.url requiere regex o template")
        return self


class IdentificadorDataLayer(_Base):
    fuente: str = "dataLayer"
    ambito: Literal["push", "estado"] = "push"
    condicion: dict[str, Any]


class IdentificadorPagina(_Base):
    modo: Literal["todos", "cualquiera"] = "todos"
    url: IdentificadorUrl | None = None
    data_layer: IdentificadorDataLayer | None = None

    @model_validator(mode="after")
    def _alguno(self) -> "IdentificadorPagina":
        if self.url is None and self.data_layer is None:
            raise ValueError("identificador_pagina necesita al menos 'url' o 'data_layer'")
        return self


class Paso(_Base):
    id: str = Field(pattern=r"^[a-zA-Z0-9_\-]+$")
    nombre_paso: str
    url_inicial: str | None = None
    acciones: list[Accion] = Field(default_factory=list)
    identificador_pagina: IdentificadorPagina
    spa: bool = False
    reintentos: int = 0
    continuar_si_falla: bool = False
    timeouts: TimeoutsPaso = Field(default_factory=TimeoutsPaso)
    settle_ms: int | None = None


class Proceso(_Base):
    version: int = 1
    nombre: str
    navegador: Navegador = Field(default_factory=Navegador)
    timeouts: Timeouts = Field(default_factory=Timeouts)
    settle_ms: int = 2000
    data_layers: list[DataLayerDef] = Field(default_factory=lambda: [DataLayerDef()])
    consentimiento: Consentimiento = Field(default_factory=Consentimiento)
    dialogos: Literal["aceptar", "cancelar", "fallar"] = "aceptar"
    pasos: list[Paso] = Field(min_length=1)

    @model_validator(mode="after")
    def _pasos(self) -> "Proceso":
        if not self.pasos[0].url_inicial and not any(a.tipo == "goto" for a in self.pasos[0].acciones):
            raise ValueError("el primer paso necesita url_inicial")
        for p in self.pasos[1:]:
            if not p.acciones and not p.url_inicial:
                raise ValueError(f"el paso '{p.id}' necesita 'acciones' o 'url_inicial'")
        ids = [p.id for p in self.pasos]
        dup = {i for i in ids if ids.count(i) > 1}
        if dup:
            raise ValueError(f"ids de paso duplicados: {', '.join(sorted(dup))}")
        return self
