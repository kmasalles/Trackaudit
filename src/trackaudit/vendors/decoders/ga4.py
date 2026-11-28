"""Decoder GA4 (/g/collect, protocolo v2).

- Parámetros comunes en la query (tid, cid, dl, dt, gcs, gcd...).
- Un body con varias líneas = varios eventos (batching); cada línea es otra query.
- ep.X -> params.X (texto), epn.X -> params.X (número), up.X/upn.X -> user.X,
  pr1..prN -> items[] (id~nm~pr~qt...), cu -> params.currency.
"""
from __future__ import annotations

from typing import Any

from .generic import qs_a_dict, query_de

ITEM_KEYS = {
    "id": "item_id", "nm": "item_name", "br": "item_brand", "ca": "item_category",
    "c2": "item_category2", "c3": "item_category3", "c4": "item_category4", "c5": "item_category5",
    "va": "item_variant", "pr": "price", "qt": "quantity", "cp": "coupon", "ds": "discount",
    "af": "affiliation", "lp": "index", "ln": "item_list_name", "li": "item_list_id",
    "lo": "location_id", "ps": "promotion_id", "pn": "promotion_name", "cn": "creative_name",
    "cs": "creative_slot",
}
NUMERICOS = {"price", "discount"}
ENTEROS = {"quantity", "index"}


def _num(v: str) -> Any:
    try:
        f = float(v)
        return int(f) if f.is_integer() and "." not in v else f
    except (TypeError, ValueError):
        return v


def parsear_item(texto: str) -> dict[str, Any]:
    item: dict[str, Any] = {}
    custom_k: dict[str, str] = {}
    custom_v: dict[str, str] = {}
    for parte in texto.split("~"):
        if len(parte) < 2:
            continue
        clave, valor = parte[:2], parte[2:]
        if clave[0] == "k" and clave[1:].isdigit():
            custom_k[clave[1:]] = valor
            continue
        if clave[0] == "v" and clave[1:].isdigit():
            custom_v[clave[1:]] = valor
            continue
        nombre = ITEM_KEYS.get(clave, clave)
        if nombre in NUMERICOS:
            item[nombre] = _num(valor) if valor else valor
            if isinstance(item[nombre], int):
                item[nombre] = float(item[nombre])
        elif nombre in ENTEROS:
            try:
                item[nombre] = int(float(valor))
            except ValueError:
                item[nombre] = valor
        else:
            item[nombre] = valor
    for idx, k in custom_k.items():
        item[k] = custom_v.get(idx)
    return item


def normalizar_ga4(raw: dict[str, Any]) -> dict[str, Any]:
    datos: dict[str, Any] = {}
    params: dict[str, Any] = {}
    user: dict[str, Any] = {}
    items: list[tuple[int, dict[str, Any]]] = []
    for k, v in raw.items():
        if isinstance(v, list):
            v = v[-1]
        if k.startswith("ep."):
            params[k[3:]] = v
        elif k.startswith("epn."):
            params[k[4:]] = _num(v)
        elif k.startswith("up."):
            user[k[3:]] = v
        elif k.startswith("upn."):
            user[k[4:]] = _num(v)
        elif k.startswith("pr") and k[2:].isdigit():
            items.append((int(k[2:]), parsear_item(v)))
        elif k == "cu":
            params["currency"] = v
        else:
            datos[k] = v
    datos["params"] = params
    if user:
        datos["user"] = user
    if items:
        datos["items"] = [it for _, it in sorted(items, key=lambda x: x[0])]
    return datos


def decode_ga4(url: str, metodo: str, post_data: str | None, evento_desde: str | None = None):
    comunes = query_de(url)
    lineas = [l for l in (post_data or "").replace("\r", "").split("\n") if l.strip()]
    if not lineas:
        raw = comunes
        datos = normalizar_ga4(raw)
        return [(datos.get("en"), datos)]
    hits = []
    for linea in lineas:
        raw = dict(comunes)
        raw.update(qs_a_dict(linea))
        datos = normalizar_ga4(raw)
        hits.append((datos.get("en"), datos))
    return hits
