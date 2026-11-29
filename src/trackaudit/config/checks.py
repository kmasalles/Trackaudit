"""Esquema 3: configuración de ejecución (checks, vendors custom, captura, salidas)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

MODULOS = ("data_layer", "analytics_events", "marketing_pixels", "consent", "otros")


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Modulo(_Base):
    activo: bool = True
    severidad_minima: Literal["error", "warning"] = "error"
    vendors: list[str] | None = None
    # solo consent
    modo: Literal["antes_de_consentir", "estado_por_evento", "ambos"] = "ambos"
    vendors_permitidos_sin_consentimiento: list[str] = Field(default_factory=lambda: ["gtm", "onetrust", "cookiebot"])


def _a_modulo(v: Any) -> Any:
    if isinstance(v, bool):
        return {"activo": v}
    return v


class ChecksPaso(_Base):
    data_layer: Modulo | None = None
    analytics_events: Modulo | None = None
    marketing_pixels: Modulo | None = None
    consent: Modulo | None = None
    otros: Modulo | None = None

    @field_validator(*MODULOS, mode="before")
    @classmethod
    def _bool(cls, v: Any) -> Any:
        return _a_modulo(v)


class ChecksConfig(_Base):
    data_layer: Modulo = Field(default_factory=Modulo)
    analytics_events: Modulo = Field(default_factory=Modulo)
    marketing_pixels: Modulo = Field(default_factory=Modulo)
    consent: Modulo = Field(default_factory=lambda: Modulo(activo=False))
    otros: Modulo = Field(default_factory=Modulo)
    no_configurado: Literal["informar", "warning"] = "informar"
    por_paso: dict[str, ChecksPaso] = Field(default_factory=dict)

    @field_validator(*MODULOS, mode="before")
    @classmethod
    def _bool(cls, v: Any) -> Any:
        return _a_modulo(v)

    def modulo(self, nombre: str, paso: str | None = None) -> Modulo:
        base: Modulo = getattr(self, nombre)
        if paso and paso in self.por_paso:
            override = getattr(self.por_paso[paso], nombre)
            if override is not None:
                datos = base.model_dump()
                datos.update(override.model_dump(exclude_unset=True))
                return Modulo(**datos)
        return base


class MatchFirma(_Base):
    dominio: str | None = None
    path: str | None = None
    metodo: str | None = None
    parametros: dict[str, str] = Field(default_factory=dict)


class FirmaVendor(_Base):
    id: str
    nombre: str
    categoria: Literal["analitica", "marketing", "cmp", "server_side", "tag_manager", "otro"]
    match: MatchFirma
    decoder: str = "query"
    evento_desde: str | None = None


class CapturaConfig(_Base):
    ignorar_dominios: list[str] = Field(default_factory=list)
    guardar_bodies_respuesta: bool = False
    screenshot: Literal["nunca", "por_paso", "solo_errores"] = "por_paso"
    har: bool = False


class Salidas(_Base):
    dir: str = "./reports/${fecha}_${proceso}"
    html: bool = True
    json_: bool = Field(default=True, alias="json")
    sqlite: bool = True
    consola: Literal["resumen", "detalle"] = "resumen"
    fail_on: Literal["error", "warning"] = "error"


class RunConfig(_Base):
    proceso: str | None = None
    guia: str | None = None
    entorno: dict[str, str] = Field(default_factory=dict)
    checks: ChecksConfig = Field(default_factory=ChecksConfig)
    vendors_custom: list[FirmaVendor] = Field(default_factory=list)
    captura: CapturaConfig = Field(default_factory=CapturaConfig)
    salidas: Salidas = Field(default_factory=Salidas)
