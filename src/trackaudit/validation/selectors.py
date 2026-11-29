"""Selectores de campos: rutas con puntos, índices y comodín.

    page.name                -> obj["page"]["name"]  (o obj["page.name"] si existe literal)
    ecommerce.items[0].id    -> primer item
    items[*].price           -> lista con el price de cada item
    items[-1].item_id        -> último item
"""
from __future__ import annotations

import re
from typing import Any

_TOKEN = re.compile(r"([^.\[\]]+)|\[(\*|-?\d+)\]")

FALTA = object()


def tokenizar(ruta: str) -> list[str | int]:
    tokens: list[str | int] = []
    for m in _TOKEN.finditer(ruta):
        if m.group(1) is not None:
            tokens.append(m.group(1))
        else:
            idx = m.group(2)
            tokens.append("*" if idx == "*" else int(idx))
    return tokens


def _seleccionar(obj: Any, tokens: list[str | int]) -> Any:
    cur = obj
    for i, tok in enumerate(tokens):
        if tok == "*":
            if not isinstance(cur, list):
                return FALTA
            resto = tokens[i + 1:]
            vals = [_seleccionar(x, resto) for x in cur]
            return [v for v in vals if v is not FALTA]
        if isinstance(tok, int):
            if isinstance(cur, list) and -len(cur) <= tok < len(cur):
                cur = cur[tok]
                continue
            # índice numérico sobre dict con claves "0","1" (arguments serializados)
            if isinstance(cur, dict) and str(tok) in cur:
                cur = cur[str(tok)]
                continue
            return FALTA
        if isinstance(cur, dict):
            if tok in cur:
                cur = cur[tok]
                continue
            # clave literal con puntos: "page.name" guardado tal cual
            resto_literal = ".".join(str(t) for t in tokens[i:] if not isinstance(t, int) and t != "*")
            if resto_literal in cur and all(isinstance(t, str) and t != "*" for t in tokens[i:]):
                return cur[resto_literal]
            return FALTA
        if isinstance(cur, list) and isinstance(tok, str) and tok.isdigit():
            j = int(tok)
            if j < len(cur):
                cur = cur[j]
                continue
        return FALTA
    return cur


def seleccionar(obj: Any, ruta: str) -> tuple[bool, Any]:
    """Devuelve (encontrado, valor)."""
    if ruta in ("", "$", "."):
        return True, obj
    if isinstance(obj, dict) and ruta in obj:
        return True, obj[ruta]
    v = _seleccionar(obj, tokenizar(ruta))
    if v is FALTA:
        return False, None
    return True, v


def rutas_hoja(obj: Any, prefijo: str = "", max_items: int = 50) -> list[str]:
    """Enumera las rutas de las hojas de un objeto (para detectar campos no declarados)."""
    out: list[str] = []
    if isinstance(obj, dict):
        if not obj and prefijo:
            out.append(prefijo)
        for k, v in obj.items():
            out.extend(rutas_hoja(v, f"{prefijo}.{k}" if prefijo else str(k), max_items))
    elif isinstance(obj, list):
        if not obj and prefijo:
            out.append(prefijo)
        for i, v in enumerate(obj[:max_items]):
            out.extend(rutas_hoja(v, f"{prefijo}[{i}]", max_items))
    else:
        out.append(prefijo)
    return out
