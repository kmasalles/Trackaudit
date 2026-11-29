"""Evaluación pura del identificador de página (sin navegador).

Dos modos combinables (modo `todos` = AND, `cualquiera` = OR):
  - url: regex sobre la URL completa, o template de path (/producto/{slug})
  - data_layer: condición sobre un push del paso (ámbito push) o sobre el estado acumulado (ámbito estado)
"""
from __future__ import annotations

import re
from typing import Any, Iterable
from urllib.parse import urlsplit

from ..config.process import IdentificadorPagina, IdentificadorUrl
from ..modelos import DataLayerEvento
from .refs import Contexto
from .rules import cumple_condicion


def template_a_regex(template: str) -> str:
    partes = re.split(r"(\{[^}]+\})", template)
    out = []
    for p in partes:
        if p.startswith("{") and p.endswith("}"):
            out.append(r"[^/?#]+")
        else:
            out.append(re.escape(p))
    return "".join(out) + r"/?$"


def cumple_url(ident: IdentificadorUrl, url: str) -> bool:
    if ident.regex:
        return re.search(ident.regex, url) is not None
    partes = urlsplit(url)
    objetivo = partes.path + (("?" + partes.query) if ident.incluir_query and partes.query else "")
    return re.search(template_a_regex(ident.template or ""), objetivo) is not None


def evaluar_identificador(
    ident: IdentificadorPagina,
    url: str,
    eventos_paso: Iterable[DataLayerEvento],
    estado_dl: dict[str, Any],
) -> tuple[bool, dict[str, Any]]:
    """Evaluación pura (sin navegador). Devuelve (cumple, detalle)."""
    resultados: dict[str, Any] = {}
    if ident.url is not None:
        resultados["url"] = cumple_url(ident.url, url)
    if ident.data_layer is not None:
        dl = ident.data_layer
        ctx = Contexto(url=url, dl_estado=estado_dl)
        if dl.ambito == "estado":
            estado = estado_dl.get(dl.fuente)
            ok = estado is not None and cumple_condicion(dl.condicion, estado, ctx)
            resultados["data_layer"] = ok
        else:
            match = next((e for e in eventos_paso if e.fuente == dl.fuente
                          and cumple_condicion(dl.condicion, e.datos, ctx)), None)
            resultados["data_layer"] = match is not None
            if match is not None:
                resultados["dl_evento"] = match.id
    checks = [v for k, v in resultados.items() if k in ("url", "data_layer")]
    cumple = all(checks) if ident.modo == "todos" else any(checks)
    return cumple, {"modo": ident.modo, "url_evaluada": url, **resultados}
