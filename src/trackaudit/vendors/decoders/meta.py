"""Decoder Meta Pixel (facebook.com/tr, GET o POST form/multipart).

cd[x] -> cd.x ; ud[x] -> ud.x ; content_ids/contents en JSON se parsean a lista.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .generic import qs_a_dict, query_de

_CORCHETES = re.compile(r"^(cd|ud|cdl|it)\[(.+?)\]$")


def _parsear_valor(v: Any) -> Any:
    if isinstance(v, str) and v[:1] in "[{":
        try:
            return json.loads(v)
        except json.JSONDecodeError:
            return v
    return v


def _multipart(post_data: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for m in re.finditer(r'name="([^"]+)"\r?\n\r?\n(.*?)\r?\n--', post_data, re.S):
        out[m.group(1)] = m.group(2)
    return out


def decode_meta(url: str, metodo: str, post_data: str | None, evento_desde: str | None = None):
    raw = query_de(url)
    if post_data:
        raw.update(_multipart(post_data) if "Content-Disposition" in post_data else qs_a_dict(post_data))
    datos: dict[str, Any] = {}
    for k, v in raw.items():
        m = _CORCHETES.match(k)
        if m:
            datos.setdefault(m.group(1), {})[m.group(2)] = _parsear_valor(v)
        else:
            datos[k] = v
    return [(datos.get("ev"), datos)]
