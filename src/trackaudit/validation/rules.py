"""Reglas de campo.

Una regla puede ser:
  - un escalar o lista -> atajo de `igual` (admite ${refs})
  - un dict con cualquier combinación de:
      igual, regex, tipo, enum, rango, longitud, contiene, no_vacio,
      regla (obligatorio | opcional | prohibido), coincide_con_url_parametro,
      ref, para_cada, severidad (error | warning)
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from ..modelos import Estado
from .refs import Contexto, RefNoResuelta
from .selectors import seleccionar

CLAVES_REGLA = {
    "igual", "regex", "tipo", "enum", "rango", "longitud", "contiene", "no_vacio", "regla",
    "coincide_con_url_parametro", "ref", "para_cada", "severidad",
}


class ReglaInvalida(ValueError):
    pass


@dataclass
class ResultadoCampo:
    campo: str
    estado: Estado
    mensaje: str
    esperado: Any = None
    capturado: Any = None


# ---------------------------------------------------------------------------------------
# comparaciones
# ---------------------------------------------------------------------------------------
def _como_num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        try:
            f = float(v.strip())
            return f if math.isfinite(f) else None
        except ValueError:
            return None
    return None


def valores_iguales(esperado: Any, capturado: Any) -> bool:
    """Igualdad tolerante: '29.99' == 29.99, True == 'true', listas elemento a elemento."""
    if esperado == capturado:
        return True
    if isinstance(esperado, list) and isinstance(capturado, list):
        return len(esperado) == len(capturado) and all(valores_iguales(a, b) for a, b in zip(esperado, capturado))
    if isinstance(esperado, list) and len(esperado) == 1 and not isinstance(capturado, list):
        return valores_iguales(esperado[0], capturado)
    if isinstance(capturado, list) and len(capturado) == 1 and not isinstance(esperado, list):
        return valores_iguales(esperado, capturado[0])
    if isinstance(esperado, bool) or isinstance(capturado, bool):
        return str(esperado).lower() == str(capturado).lower()
    a, b = _como_num(esperado), _como_num(capturado)
    if a is not None and b is not None:
        return abs(a - b) <= 1e-6 * max(1.0, abs(a), abs(b))
    if isinstance(esperado, (dict, list)) or isinstance(capturado, (dict, list)):
        return False
    return str(esperado) == str(capturado)


TIPOS = {
    "string": lambda v: isinstance(v, str),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
    "null": lambda v: v is None,
    "numeric_string": lambda v: isinstance(v, str) and _como_num(v) is not None,
}


def _tipo_de(v: Any) -> str:
    for nombre in ("null", "boolean", "integer", "number", "string", "array", "object"):
        if TIPOS[nombre](v):
            return nombre
    return type(v).__name__


# ---------------------------------------------------------------------------------------
# evaluación
# ---------------------------------------------------------------------------------------
def normalizar_regla(regla: Any) -> dict[str, Any]:
    if isinstance(regla, dict):
        desconocidas = set(regla) - CLAVES_REGLA
        if desconocidas:
            # un dict sin claves de regla es un valor esperado literal (igualdad de objeto)
            if not (set(regla) & CLAVES_REGLA):
                return {"igual": regla}
            raise ReglaInvalida(f"claves de regla desconocidas: {', '.join(sorted(desconocidas))}")
        return dict(regla)
    return {"igual": regla}


def evaluar_campo(ruta: str, regla: Any, objeto: Any, ctx: Contexto) -> list[ResultadoCampo]:
    """Evalúa una regla sobre el campo `ruta` de `objeto`. Devuelve uno o varios resultados."""
    r = normalizar_regla(regla)
    severidad = r.get("severidad", "error")
    presencia = r.get("regla", "obligatorio")
    encontrado, valor = seleccionar(objeto, ruta)

    def _sev(estado: Estado) -> Estado:
        return Estado.WARNING if (estado == Estado.ERROR and severidad == "warning") else estado

    # --- presencia ----------------------------------------------------------------
    if presencia == "prohibido":
        if encontrado and valor not in (None, ""):
            return [ResultadoCampo(ruta, _sev(Estado.ERROR), "campo prohibido presente", "(ausente)", valor)]
        return [ResultadoCampo(ruta, Estado.OK, "campo prohibido ausente", "(ausente)", None)]
    if not encontrado:
        if presencia == "opcional":
            return [ResultadoCampo(ruta, Estado.WARNING, "campo opcional ausente", _desc(r, ctx), None)]
        return [ResultadoCampo(ruta, _sev(Estado.ERROR), "campo obligatorio ausente", _desc(r, ctx), None)]

    # --- para_cada (arrays) ----------------------------------------------------------
    if "para_cada" in r:
        if not isinstance(valor, list):
            return [ResultadoCampo(ruta, _sev(Estado.ERROR), "se esperaba una lista", "array", valor)]
        res: list[ResultadoCampo] = []
        sub = r["para_cada"]
        if not isinstance(sub, dict):
            raise ReglaInvalida("para_cada debe ser un mapa ruta -> regla")
        for i, elem in enumerate(valor):
            for sub_ruta, sub_regla in sub.items():
                for x in evaluar_campo(sub_ruta, sub_regla, elem, ctx):
                    x.campo = f"{ruta}[{i}].{x.campo}"
                    res.append(x)
        if not valor:
            res.append(ResultadoCampo(ruta, Estado.WARNING, "lista vacía: para_cada no evaluó nada", None, valor))
        return res

    fallos: list[tuple[str, Any]] = []
    try:
        if "igual" in r:
            esperado = ctx.resolver(r["igual"])
            if not valores_iguales(esperado, valor):
                fallos.append(("valor distinto", esperado))
        if "ref" in r:
            esperado = ctx.resolver(r["ref"])
            if not valores_iguales(esperado, valor):
                fallos.append((f"no coincide con {r['ref']}", esperado))
        if "coincide_con_url_parametro" in r:
            p = r["coincide_con_url_parametro"]
            ok, esperado = ctx.url_param(p)
            if not ok:
                raise RefNoResuelta(f"la URL no tiene el parámetro '{p}'")
            if not valores_iguales(esperado, valor):
                fallos.append((f"no coincide con el parámetro de URL '{p}'", esperado))
    except RefNoResuelta as e:
        return [ResultadoCampo(ruta, Estado.WARNING, f"referencia no resuelta: {e}", r.get("ref") or r.get("igual"), valor)]

    if "regex" in r:
        patron = ctx.resolver(r["regex"])
        vals = valor if isinstance(valor, list) else [valor]
        if not vals or not all(v is not None and re.search(patron, str(v)) for v in vals):
            fallos.append(("no cumple la regex", f"/{patron}/"))
    if "tipo" in r:
        t = r["tipo"]
        if t not in TIPOS:
            raise ReglaInvalida(f"tipo desconocido: {t}")
        if not TIPOS[t](valor):
            fallos.append((f"tipo incorrecto ({_tipo_de(valor)})", t))
    if "enum" in r:
        opciones = ctx.resolver(r["enum"])
        if not any(valores_iguales(o, valor) for o in opciones):
            fallos.append(("valor fuera de la lista permitida", opciones))
    if "rango" in r:
        n = _como_num(valor)
        mn, mx = r["rango"].get("min"), r["rango"].get("max")
        if n is None or (mn is not None and n < mn) or (mx is not None and n > mx):
            fallos.append(("fuera de rango", r["rango"]))
    if "longitud" in r:
        try:
            ln = len(valor)
        except TypeError:
            ln = None
        mn, mx = r["longitud"].get("min"), r["longitud"].get("max")
        if ln is None or (mn is not None and ln < mn) or (mx is not None and ln > mx):
            fallos.append((f"longitud incorrecta ({ln})", r["longitud"]))
    if "contiene" in r:
        esperado = ctx.resolver(r["contiene"])
        if isinstance(valor, list):
            ok = any(valores_iguales(esperado, v) for v in valor)
        else:
            ok = str(esperado) in str(valor)
        if not ok:
            fallos.append(("no contiene el valor esperado", esperado))
    if r.get("no_vacio") and valor in (None, "", [], {}):
        fallos.append(("valor vacío", "no vacío"))

    if fallos:
        msg = "; ".join(m for m, _ in fallos)
        esperado = fallos[0][1] if len(fallos) == 1 else [e for _, e in fallos]
        return [ResultadoCampo(ruta, _sev(Estado.ERROR), msg, esperado, valor)]
    return [ResultadoCampo(ruta, Estado.OK, "ok", _desc(r, ctx), valor)]


def _desc(r: dict[str, Any], ctx: Contexto) -> Any:
    """Descripción legible de lo esperado, para el informe."""
    for k in ("igual", "ref"):
        if k in r:
            try:
                return ctx.resolver(r[k])
            except RefNoResuelta:
                return r[k]
    partes = {k: v for k, v in r.items() if k not in ("regla", "severidad")}
    if not partes:
        return "(presente)"
    if len(partes) == 1:
        k, v = next(iter(partes.items()))
        if k == "regex":
            return f"/{v}/"
        if k == "tipo":
            return f"tipo {v}"
    return partes


def cumple_condicion(condicion: dict[str, Any], objeto: Any, ctx: Contexto | None = None) -> bool:
    """True si el objeto cumple todas las reglas (sin contar avisos de opcionales)."""
    ctx = ctx or Contexto()
    for ruta, regla in condicion.items():
        for res in evaluar_campo(ruta, regla, objeto, ctx):
            if res.estado == Estado.ERROR:
                return False
            if res.estado == Estado.WARNING and res.mensaje.startswith("referencia no resuelta"):
                return False
            if res.estado == Estado.WARNING and normalizar_regla(regla).get("severidad") == "warning":
                return False
    return True


def fallos_de(condicion: dict[str, Any], objeto: Any, ctx: Contexto) -> int:
    """Número de reglas que fallan (para elegir el mejor candidato)."""
    n = 0
    for ruta, regla in condicion.items():
        try:
            for res in evaluar_campo(ruta, regla, objeto, ctx):
                if res.estado in (Estado.ERROR, Estado.WARNING):
                    n += 1
        except ReglaInvalida:
            n += 1
    return n
