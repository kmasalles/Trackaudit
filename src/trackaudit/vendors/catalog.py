"""Catálogo de vendors: firmas builtin + custom, y clasificación de requests."""
from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from typing import Any
from urllib.parse import urlsplit

import yaml

from ..config.checks import FirmaVendor
from ..modelos import Hit, RequestCapturada
from .decoders import obtener_decoder
from .decoders.generic import qs_a_dict, query_de


@dataclass
class FirmaCompilada:
    firma: FirmaVendor
    dominio: re.Pattern[str] | None
    path: re.Pattern[str] | None
    metodo: str | None
    parametros: dict[str, re.Pattern[str]]

    def encaja(self, host: str, path: str, metodo: str, params: dict[str, Any]) -> bool:
        if self.dominio and not self.dominio.search(host):
            return False
        if self.path and not self.path.search(path):
            return False
        if self.metodo and self.metodo.upper() != metodo.upper():
            return False
        for k, patron in self.parametros.items():
            v = params.get(k)
            if v is None or not patron.search(str(v if not isinstance(v, list) else v[0])):
                return False
        return True


def cargar_builtin() -> list[FirmaVendor]:
    texto = resources.files("trackaudit.vendors").joinpath("builtin.yaml").read_text(encoding="utf-8")
    return [FirmaVendor.model_validate(f) for f in yaml.safe_load(texto)["firmas"]]


class Catalogo:
    def __init__(self, custom: list[FirmaVendor] | None = None, incluir_builtin: bool = True) -> None:
        firmas: list[FirmaVendor] = []
        custom = custom or []
        ids_custom = {f.id for f in custom}
        # las custom van primero (más específicas) y reemplazan a las builtin con el mismo id
        firmas.extend(custom)
        if incluir_builtin:
            firmas.extend(f for f in cargar_builtin() if f.id not in ids_custom)
        self.firmas = [self._compilar(f) for f in firmas]
        for f in firmas:
            obtener_decoder(f.decoder)  # falla pronto si el decoder no existe

    @staticmethod
    def _compilar(f: FirmaVendor) -> FirmaCompilada:
        return FirmaCompilada(
            firma=f,
            dominio=re.compile(f.match.dominio, re.I) if f.match.dominio else None,
            path=re.compile(f.match.path) if f.match.path else None,
            metodo=f.match.metodo,
            parametros={k: re.compile(v) for k, v in f.match.parametros.items()},
        )

    def identificar(self, url: str, metodo: str = "GET", post_data: str | None = None) -> FirmaVendor | None:
        partes = urlsplit(url)
        host = partes.hostname or ""
        params = query_de(url)
        if post_data and "=" in post_data and "\n" not in post_data.strip() and not post_data.lstrip().startswith("{"):
            params = {**qs_a_dict(post_data), **params}
        for fc in self.firmas:
            if fc.encaja(host, partes.path, metodo, params):
                return fc.firma
        return None

    def por_id(self, vendor_id: str) -> FirmaVendor | None:
        return next((fc.firma for fc in self.firmas if fc.firma.id == vendor_id), None)

    def clasificar(self, req: RequestCapturada) -> RequestCapturada:
        firma = self.identificar(req.url, req.metodo, req.post_data)
        if firma is None:
            return req
        req.vendor, req.vendor_nombre, req.categoria = firma.id, firma.nombre, firma.categoria
        decoder = obtener_decoder(firma.decoder)
        req.hits = []
        for i, (evento, datos) in enumerate(decoder(req.url, req.metodo, req.post_data, firma.evento_desde)):
            req.hits.append(Hit(
                id=f"{req.id}.{i}", request_id=req.id, paso=req.paso, ts=req.ts,
                vendor=firma.id, vendor_nombre=firma.nombre, categoria=firma.categoria,
                evento=evento, datos=datos,
            ))
        return req

    def listar(self) -> list[FirmaVendor]:
        return [fc.firma for fc in self.firmas]
