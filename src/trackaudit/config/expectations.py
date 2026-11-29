"""Esquema 2: guía de expectativas."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .process import IdentificadorPagina


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class Cardinalidad(_Base):
    min: int | None = None
    max: int | None = None


class Expectativa(_Base):
    """Expectativa común a data layer, analítica, píxeles y 'otros'."""

    alias: str | None = None
    vendor: str | None = None
    evento: str | None = None
    tipo: Literal["cookie", "request", "pii"] | None = None  # solo esperado_otros
    nombre: str | None = None  # cookie
    firma: str | None = None  # request: id de firma del catálogo
    patron: str | None = None  # pii
    valor: Any = None  # cookie: regla sobre el valor
    match: dict[str, Any] = Field(default_factory=dict)
    regla: Literal["obligatorio", "opcional", "prohibido"] = "obligatorio"
    cardinalidad: Cardinalidad = Field(default_factory=Cardinalidad)
    campos: dict[str, Any] = Field(default_factory=dict)
    parametros: dict[str, Any] = Field(default_factory=dict)
    severidad: Literal["error", "warning"] = "error"
    descripcion: str | None = None

    def reglas_campos(self) -> dict[str, Any]:
        return {**self.campos, **self.parametros}

    def etiqueta(self) -> str:
        if self.descripcion:
            return self.descripcion
        if self.tipo == "cookie":
            return f"cookie {self.nombre}"
        if self.tipo == "request":
            return f"request {self.firma}"
        if self.tipo == "pii":
            return "PII prohibida"
        partes = [p for p in (self.vendor, self.evento) if p]
        if self.match:
            partes.append(" ".join(f"{k}={v}" for k, v in self.match.items()))
        return " ".join(str(p) for p in partes) or (self.alias or "expectativa")


class BloqueExpectativas(_Base):
    esperado_data_layer: list[Expectativa] = Field(default_factory=list)
    esperado_eventos_analitica: list[Expectativa] = Field(default_factory=list)
    esperado_pixeles_marketing: list[Expectativa] = Field(default_factory=list)
    esperado_otros: list[Expectativa] = Field(default_factory=list)

    @model_validator(mode="after")
    def _req(self) -> "BloqueExpectativas":
        for e in self.esperado_eventos_analitica + self.esperado_pixeles_marketing:
            if not e.vendor:
                raise ValueError(f"la expectativa '{e.etiqueta()}' necesita 'vendor'")
        for e in self.esperado_otros:
            if not e.tipo:
                raise ValueError("cada entrada de esperado_otros necesita 'tipo' (cookie, request, pii)")
            if e.tipo == "cookie" and not e.nombre:
                raise ValueError("esperado_otros tipo cookie necesita 'nombre'")
            if e.tipo == "request" and not e.firma:
                raise ValueError("esperado_otros tipo request necesita 'firma'")
            if e.tipo == "pii" and not e.patron:
                raise ValueError("esperado_otros tipo pii necesita 'patron'")
        for e in self.esperado_data_layer:
            if not e.match and not e.evento:
                raise ValueError("cada expectativa de data layer necesita 'match' o 'evento'")
        return self


class PaginaEsperada(BloqueExpectativas):
    paso: str | None = None
    identificador_pagina: IdentificadorPagina | None = None
    orden_importa: bool = False
    campos_no_declarados: Literal["no_configurado", "ignorar", "warning"] = "no_configurado"

    @model_validator(mode="after")
    def _vinculo(self) -> "PaginaEsperada":
        if not self.paso and not self.identificador_pagina:
            raise ValueError("cada página de la guía necesita 'paso' o 'identificador_pagina'")
        return self


class Guia(_Base):
    version: int = 1
    nombre: str
    todas_las_paginas: BloqueExpectativas = Field(default_factory=BloqueExpectativas)
    paginas: list[PaginaEsperada] = Field(default_factory=list)

    @model_validator(mode="after")
    def _alias_unicos(self) -> "Guia":
        vistos: set[str] = set()
        bloques = [self.todas_las_paginas, *self.paginas]
        for b in bloques:
            for lista in (b.esperado_data_layer, b.esperado_eventos_analitica,
                          b.esperado_pixeles_marketing, b.esperado_otros):
                for e in lista:
                    if e.alias:
                        if e.alias in vistos:
                            raise ValueError(f"alias duplicado en la guía: {e.alias}")
                        vistos.add(e.alias)
        return self
