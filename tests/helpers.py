"""Constructores de sesiones sintéticas para testear el motor de validación sin navegador."""
from __future__ import annotations

from typing import Any

from trackaudit.config.expectations import Guia
from trackaudit.modelos import DataLayerEvento, Hit, PasoEjecutado, RequestCapturada, Sesion


class SesionFalsa:
    def __init__(self) -> None:
        self.s = Sesion(run_id="test", proceso="test", inicio=0)
        self._dl = 0
        self._req = 0
        self.t = 1000.0

    def paso(self, pid: str, url: str, estado: str = "OK", dl_estado: dict | None = None,
             cookies: list | None = None, consentimiento_ts: float | None = None) -> "SesionFalsa":
        self.s.pasos.append(PasoEjecutado(id=pid, nombre=pid, estado=estado, url_final=url, inicio=self.t,
                                          fin=self.t + 5000, dl_estado_final=dl_estado or {},
                                          cookies=cookies or [], consentimiento_ts=consentimiento_ts,
                                          identificador={"modo": "todos", "url": True}))
        return self

    def push(self, paso: str, datos: Any, url: str = "https://tienda.test/", fuente: str = "dataLayer") -> "SesionFalsa":
        self._dl += 1
        self.t += 10
        self.s.data_layer.append(DataLayerEvento(id=self._dl, paso=paso, fuente=fuente, indice=self._dl,
                                                 tipo="push", ts=self.t, url=url, datos=datos, estado=None))
        return self

    def hit(self, paso: str, vendor: str, evento: str, datos: dict[str, Any], categoria: str | None = None,
            url_doc: str = "https://tienda.test/") -> "SesionFalsa":
        self._req += 1
        self.t += 10
        cat = categoria or ("analitica" if vendor in ("ga4", "adobe_analytics") else "marketing")
        r = RequestCapturada(id=self._req, paso=paso, cdp_id=str(self._req), ts=self.t,
                             url=f"https://{vendor}.test/collect", metodo="GET", vendor=vendor, vendor_nombre=vendor,
                             categoria=cat, frame_url=url_doc)
        r.hits.append(Hit(id=f"{self._req}.0", request_id=self._req, paso=paso, ts=self.t, vendor=vendor,
                          vendor_nombre=vendor, categoria=cat, evento=evento, datos=datos))
        self.s.requests.append(r)
        return self


def guia(d: dict[str, Any]) -> Guia:
    return Guia.model_validate({"version": 1, "nombre": "test", **d})


def estados(res, **filtros) -> list[str]:  # type: ignore[no-untyped-def]
    out = []
    for v in res.veredictos:
        if all(getattr(v, k) == val for k, val in filtros.items()):
            out.append(v.estado)
    return out
