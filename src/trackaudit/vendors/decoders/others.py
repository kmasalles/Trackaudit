"""Decoders de Google Ads, Floodlight, LinkedIn y Adobe Analytics."""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import unquote, urlsplit

from .generic import qs_a_dict, query_de


def decode_google_ads(url: str, metodo: str, post_data: str | None, evento_desde: str | None = None):
    datos = query_de(url)
    path = urlsplit(url).path
    m = re.search(r"/pagead/([a-z0-9\-]+)/(\d+)/?", path)
    if m:
        datos["conversion_id"] = m.group(2)
        tipo = m.group(1)
    else:
        tipo = ""
    if "label" in datos and "conversion" in tipo:
        evento = "conversion"
    elif "user-list" in tipo or "viewthrough" in tipo:
        evento = "remarketing"
    else:
        evento = "conversion" if datos.get("label") else "remarketing"
    datos["tipo_endpoint"] = tipo
    return [(evento, datos)]


def decode_floodlight(url: str, metodo: str, post_data: str | None, evento_desde: str | None = None):
    # fls.doubleclick.net/activityi;src=123;type=abc;cat=def;ord=1?
    path = urlsplit(url).path
    datos: dict[str, Any] = query_de(url)
    for trozo in path.split(";")[1:]:
        if "=" in trozo:
            k, v = trozo.split("=", 1)
            datos[k] = unquote(v)
    evento = datos.get("cat")
    return [(evento, datos)]


def decode_linkedin(url: str, metodo: str, post_data: str | None, evento_desde: str | None = None):
    datos = query_de(url)
    if post_data and "=" in post_data:
        datos.update(qs_a_dict(post_data))
    evento = "conversion" if datos.get("conversionId") else "pageview"
    return [(evento, datos)]


def decode_adobe(url: str, metodo: str, post_data: str | None, evento_desde: str | None = None):
    datos = query_de(url)
    if post_data:
        datos.update(qs_a_dict(post_data))
    m = re.search(r"/b/ss/([^/]+)/", urlsplit(url).path)
    if m:
        datos["rsid"] = m.group(1)
    # contextData: c.a.b=... formatos anidados (c. ... .c) se aplanan a contextData.x
    if datos.get("pe") in ("lnk_o", "lnk_d", "lnk_e"):
        evento = "link"
    else:
        evento = "pageview"
    if datos.get("events"):
        datos["events_lista"] = [e.split("=")[0].split(":")[0] for e in str(datos["events"]).split(",") if e]
    return [(evento, datos)]
