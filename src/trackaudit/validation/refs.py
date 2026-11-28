"""Resolución de referencias dinámicas ${...} en reglas y valores esperados.

    ${url.actual} ${url.path} ${url.host} ${url.param.<n>}
    ${dl.<fuente>.<ruta>}          estado acumulado del data layer en el momento validado
    ${captura.<alias>.<ruta>}      objeto emparejado por otra expectativa (de cualquier página)
    ${env.<VAR>}
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .selectors import seleccionar

_REF = re.compile(r"\$\{([^}]+)\}")


class RefNoResuelta(Exception):
    pass


@dataclass
class Contexto:
    url: str = ""
    dl_estado: dict[str, Any] = field(default_factory=dict)
    capturas: dict[str, Any] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)

    def url_param(self, nombre: str) -> tuple[bool, Any]:
        qs = parse_qs(urlsplit(self.url).query, keep_blank_values=True)
        if nombre in qs:
            return True, qs[nombre][0]
        return False, None

    def resolver_expr(self, expr: str) -> Any:
        expr = expr.strip()
        if expr == "url.actual" or expr == "url":
            return self.url
        if expr == "url.path":
            return urlsplit(self.url).path
        if expr == "url.host":
            return urlsplit(self.url).hostname
        if expr.startswith("url.param."):
            ok, v = self.url_param(expr[len("url.param."):])
            if not ok:
                raise RefNoResuelta(f"parámetro de URL '{expr[10:]}' no está en {self.url}")
            return v
        if expr.startswith("env."):
            nombre = expr[4:]
            if nombre in self.env:
                return self.env[nombre]
            if nombre in os.environ:
                return os.environ[nombre]
            raise RefNoResuelta(f"variable de entorno {nombre} no definida")
        if expr.startswith("dl."):
            resto = expr[3:]
            fuente, _, ruta = resto.partition(".")
            if fuente not in self.dl_estado:
                raise RefNoResuelta(f"data layer '{fuente}' sin estado")
            ok, v = seleccionar(self.dl_estado[fuente], ruta)
            if not ok:
                raise RefNoResuelta(f"'{ruta}' no existe en el estado de {fuente}")
            return v
        if expr.startswith("captura."):
            resto = expr[len("captura."):]
            alias, _, ruta = resto.partition(".")
            if alias not in self.capturas:
                raise RefNoResuelta(f"la expectativa '{alias}' no emparejó ningún evento")
            ok, v = seleccionar(self.capturas[alias], ruta)
            if not ok:
                raise RefNoResuelta(f"'{ruta}' no existe en la captura '{alias}'")
            return v
        raise RefNoResuelta(f"referencia desconocida: ${{{expr}}}")

    def resolver(self, valor: Any) -> Any:
        """Resuelve ${...}. Si la cadena es solo una referencia, conserva el tipo original."""
        if isinstance(valor, str):
            m = _REF.fullmatch(valor.strip())
            if m:
                return self.resolver_expr(m.group(1))
            if "${" in valor:
                return _REF.sub(lambda mm: str(self.resolver_expr(mm.group(1))), valor)
            return valor
        if isinstance(valor, list):
            return [self.resolver(v) for v in valor]
        if isinstance(valor, dict):
            return {k: self.resolver(v) for k, v in valor.items()}
        return valor


def contiene_ref(valor: Any) -> bool:
    if isinstance(valor, str):
        return "${" in valor
    if isinstance(valor, list):
        return any(contiene_ref(v) for v in valor)
    if isinstance(valor, dict):
        return any(contiene_ref(v) for v in valor.values())
    return False
