"""Informe HTML autocontenido (CSS y JS inline, screenshots en base64)."""
from __future__ import annotations

import json
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Any

from jinja2 import Environment, select_autoescape

from ..modelos import Sesion
from ..validation.engine import Resultado


def _fmt(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False, default=str)


def _pretty(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, indent=2, default=str)


def _hora(ts: float | None) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(ts / 1000).strftime("%H:%M:%S.%f")[:-3]


def _aplanar(d: Any, prefijo: str = "") -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    if isinstance(d, dict):
        for k, v in d.items():
            out.extend(_aplanar(v, f"{prefijo}.{k}" if prefijo else str(k)))
    elif isinstance(d, list) and d and any(isinstance(x, (dict, list)) for x in d):
        for i, v in enumerate(d):
            out.extend(_aplanar(v, f"{prefijo}[{i}]"))
    else:
        out.append((prefijo, d))
    return out


ORDEN = ["ERROR_DE_NAVEGACION", "ERROR", "WARNING", "NO_CONFIGURADO", "OK", "NO_VALIDADO", "NO_EJECUTADO"]


def generar_html(ruta: str | Path, sesion: Sesion, res: Resultado, titulo: str | None = None) -> Path:
    env = Environment(autoescape=select_autoescape(["html", "j2"]))
    env.filters["fmt"] = _fmt
    env.filters["pretty"] = _pretty
    env.filters["hora"] = _hora
    env.filters["aplanar"] = _aplanar
    plantilla = resources.files("trackaudit.reporting").joinpath("templates/report.html.j2").read_text(encoding="utf-8")
    tpl = env.from_string(plantilla)
    por_paso = res.por_paso()
    pasos = []
    for p in sesion.pasos:
        reqs = [r for r in sesion.requests_de(p.id) if r.vendor]
        reqs.sort(key=lambda r: (r.categoria or "", r.vendor or "", r.ts))
        pasos.append({
            "p": p,
            "conteo": por_paso.get(p.id, {}),
            "veredictos": sorted([v for v in res.veredictos if v.paso == p.id],
                                 key=lambda v: ORDEN.index(v.estado) if v.estado in ORDEN else 99),
            "dl": sesion.dl_de(p.id),
            "reqs": reqs,
            "otras": len([r for r in sesion.requests_de(p.id) if not r.vendor]),
        })
    html = tpl.render(
        titulo=titulo or f"trackaudit · {sesion.proceso}",
        sesion=sesion, pasos=pasos, totales=res.totales(),
        globales=[v for v in res.veredictos if v.paso is None],
        exit_code=res.exit_code(), generado=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    p = Path(ruta)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(html, encoding="utf-8")
    return p
