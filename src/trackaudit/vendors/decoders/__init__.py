"""Decoders: convierten una request de vendor en uno o varios hits legibles.

Firma de un decoder: (url, metodo, post_data, evento_desde) -> list[(evento, datos)].
"""
from __future__ import annotations

import importlib
from typing import Callable

from .generic import decode_form, decode_json, decode_query
from .ga4 import decode_ga4
from .meta import decode_meta
from .others import decode_adobe, decode_floodlight, decode_google_ads, decode_linkedin

Decoder = Callable[[str, str, "str | None", "str | None"], list[tuple["str | None", dict]]]

DECODERS: dict[str, Decoder] = {
    "query": decode_query,
    "form": decode_form,
    "json": decode_json,
    "ga4": decode_ga4,
    "meta": decode_meta,
    "adobe": decode_adobe,
    "google_ads": decode_google_ads,
    "floodlight": decode_floodlight,
    "linkedin": decode_linkedin,
}


def obtener_decoder(nombre: str) -> Decoder:
    if nombre in DECODERS:
        return DECODERS[nombre]
    if nombre.startswith("python:"):
        modulo, _, funcion = nombre[len("python:"):].partition(":")
        if not funcion:
            raise ValueError(f"decoder '{nombre}': usa python:paquete.modulo:funcion")
        return getattr(importlib.import_module(modulo), funcion)
    raise ValueError(f"decoder desconocido: {nombre}")
