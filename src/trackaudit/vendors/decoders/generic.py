from __future__ import annotations

import json
from typing import Any
from urllib.parse import parse_qsl, urlsplit


def qs_a_dict(qs: str) -> dict[str, Any]:
    """Query string -> dict. Claves repetidas se convierten en lista."""
    out: dict[str, Any] = {}
    for k, v in parse_qsl(qs, keep_blank_values=True):
        if k in out:
            out[k] = out[k] if isinstance(out[k], list) else [out[k]]
            out[k].append(v)
        else:
            out[k] = v
    return out


def query_de(url: str) -> dict[str, Any]:
    return qs_a_dict(urlsplit(url).query)


def leer_ruta(obj: Any, ruta: str | None) -> Any:
    """Ruta con puntos e índices numéricos (events.0.name)."""
    if not ruta:
        return None
    cur = obj
    for parte in ruta.split("."):
        if isinstance(cur, dict):
            cur = cur.get(parte)
        elif isinstance(cur, list) and parte.isdigit() and int(parte) < len(cur):
            cur = cur[int(parte)]
        else:
            return None
    return cur


def _evento(datos: dict[str, Any], evento_desde: str | None) -> str | None:
    v = leer_ruta(datos, evento_desde)
    return None if v is None else str(v)


def decode_query(url: str, metodo: str, post_data: str | None, evento_desde: str | None = None):
    datos = query_de(url)
    if post_data:
        cuerpo = _intentar_json(post_data)
        if isinstance(cuerpo, dict):
            datos.update(cuerpo)
        elif "=" in post_data and "\n" not in post_data.strip():
            datos.update(qs_a_dict(post_data))
    return [(_evento(datos, evento_desde), datos)]


def decode_form(url: str, metodo: str, post_data: str | None, evento_desde: str | None = None):
    datos = query_de(url)
    if post_data:
        datos.update(qs_a_dict(post_data))
    return [(_evento(datos, evento_desde), datos)]


def decode_json(url: str, metodo: str, post_data: str | None, evento_desde: str | None = None):
    datos: dict[str, Any] = {}
    cuerpo = _intentar_json(post_data) if post_data else None
    if isinstance(cuerpo, dict):
        datos.update(cuerpo)
    elif isinstance(cuerpo, list):
        return [(_evento(c, evento_desde) if isinstance(c, dict) else None,
                 c if isinstance(c, dict) else {"valor": c}) for c in cuerpo] or [(None, {})]
    q = query_de(url)
    for k, v in q.items():
        datos.setdefault(k, v)
    return [(_evento(datos, evento_desde), datos)]


def _intentar_json(texto: str | None) -> Any:
    if not texto:
        return None
    t = texto.strip()
    if not t or t[0] not in "[{":
        return None
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        return None
