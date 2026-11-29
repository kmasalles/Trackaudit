"""Modelos de datos compartidos: lo capturado en una sesión y los veredictos.

Son dataclasses planas y serializables a JSON para que el artefacto de sesión
se pueda guardar, recargar y revalidar sin volver a navegar.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class Estado(str, Enum):
    OK = "OK"
    WARNING = "WARNING"
    ERROR = "ERROR"
    NO_CONFIGURADO = "NO_CONFIGURADO"
    NO_VALIDADO = "NO_VALIDADO"  # módulo desactivado: capturado pero no validado
    ERROR_DE_NAVEGACION = "ERROR_DE_NAVEGACION"
    NO_EJECUTADO = "NO_EJECUTADO"


@dataclass
class DataLayerEvento:
    id: int
    paso: str | None
    fuente: str
    indice: int | None
    tipo: str  # pre | push | snapshot
    ts: float  # ms epoch
    url: str
    datos: Any
    estado: Any = None  # estado acumulado del modelo tras el push

    @property
    def evento(self) -> str | None:
        if isinstance(self.datos, dict):
            ev = self.datos.get("event")
            return str(ev) if ev is not None else None
        if isinstance(self.datos, list) and self.datos:
            # gtag('event', 'x') / gtag('consent', 'update', {...}) llegan como arguments
            return f"{self.datos[0]}:{self.datos[1]}" if len(self.datos) > 1 else str(self.datos[0])
        return None


@dataclass
class Hit:
    """Un evento de un vendor decodificado de una request (una request GA4 puede traer varios)."""

    id: str
    request_id: int
    paso: str | None
    ts: float
    vendor: str
    vendor_nombre: str
    categoria: str
    evento: str | None
    datos: dict[str, Any]


@dataclass
class RequestCapturada:
    id: int
    paso: str | None
    cdp_id: str
    ts: float
    url: str
    metodo: str
    tipo_recurso: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    post_data: str | None = None
    status: int | None = None
    fallo: str | None = None
    vendor: str | None = None
    vendor_nombre: str | None = None
    categoria: str | None = None
    hits: list[Hit] = field(default_factory=list)
    frame_url: str | None = None


@dataclass
class PasoEjecutado:
    id: str
    nombre: str
    estado: str = Estado.OK.value
    url_final: str | None = None
    inicio: float = 0.0
    fin: float = 0.0
    error: str | None = None
    identificador: dict[str, Any] = field(default_factory=dict)
    cookies: list[dict[str, Any]] = field(default_factory=list)
    screenshot: str | None = None  # PNG en base64
    consentimiento_ts: float | None = None
    dl_estado_final: dict[str, Any] = field(default_factory=dict)


@dataclass
class Sesion:
    run_id: str
    proceso: str
    inicio: float
    fin: float = 0.0
    navegador: str | None = None
    pasos: list[PasoEjecutado] = field(default_factory=list)
    data_layer: list[DataLayerEvento] = field(default_factory=list)
    requests: list[RequestCapturada] = field(default_factory=list)

    # -- utilidades de consulta ------------------------------------------------
    def dl_de(self, paso: str) -> list[DataLayerEvento]:
        return [e for e in self.data_layer if e.paso == paso]

    def requests_de(self, paso: str) -> list[RequestCapturada]:
        return [r for r in self.requests if r.paso == paso]

    def hits_de(self, paso: str) -> list[Hit]:
        return [h for r in self.requests if r.paso == paso for h in r.hits]

    def paso(self, paso_id: str) -> PasoEjecutado | None:
        return next((p for p in self.pasos if p.id == paso_id), None)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Sesion":
        reqs = []
        for r in d.get("requests", []):
            r = dict(r)
            r["hits"] = [Hit(**h) for h in r.get("hits", [])]
            reqs.append(RequestCapturada(**r))
        return cls(
            run_id=d["run_id"], proceso=d["proceso"], inicio=d["inicio"], fin=d.get("fin", 0.0),
            navegador=d.get("navegador"),
            pasos=[PasoEjecutado(**p) for p in d.get("pasos", [])],
            data_layer=[DataLayerEvento(**e) for e in d.get("data_layer", [])],
            requests=reqs,
        )


@dataclass
class Veredicto:
    estado: str
    modulo: str
    paso: str | None
    expectativa: str
    campo: str | None = None
    esperado: Any = None
    capturado: Any = None
    mensaje: str = ""
    evidencia: str | None = None  # id de dl:<n> o hit:<id>

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
