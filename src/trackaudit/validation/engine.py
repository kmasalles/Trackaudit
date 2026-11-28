"""Motor de validación: compara la sesión capturada con la guía de expectativas.

Trabaja solo sobre datos (Sesion + Guia + ChecksConfig), sin navegador, así que
se puede revalidar una sesión guardada contra otra versión de la guía.

Dos pasadas:
  1. Selección: para cada expectativa se buscan candidatos (pushes, hits, cookies)
     que cumplan `match`, se elige el mejor y se registra su `alias`.
  2. Evaluación: se evalúan las reglas de campo, ya con todas las referencias
     ${captura.<alias>...} disponibles, sin importar el orden de declaración.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable

from ..config.checks import ChecksConfig, Modulo
from ..config.expectations import BloqueExpectativas, Expectativa, Guia, PaginaEsperada
from ..modelos import DataLayerEvento, Estado, Hit, PasoEjecutado, Sesion, Veredicto
from .identifier import evaluar_identificador
from .refs import Contexto
from .rules import ReglaInvalida, cumple_condicion, evaluar_campo, fallos_de
from .selectors import rutas_hoja

LISTAS = (
    ("esperado_data_layer", "data_layer"),
    ("esperado_eventos_analitica", "analytics_events"),
    ("esperado_pixeles_marketing", "marketing_pixels"),
    ("esperado_otros", "otros"),
)

ORDEN_ESTADOS = [Estado.ERROR_DE_NAVEGACION, Estado.ERROR, Estado.WARNING, Estado.OK,
                 Estado.NO_CONFIGURADO, Estado.NO_VALIDADO, Estado.NO_EJECUTADO]


@dataclass
class Candidato:
    ref: str  # dl:<id> | hit:<id> | cookie:<name>
    datos: Any
    ts: float
    url: str
    dl_estado: dict[str, Any]
    origen: Any = None


@dataclass
class Unidad:
    exp: Expectativa
    lista: str
    modulo: str
    paso: PasoEjecutado
    pagina: PaginaEsperada | None
    orden: int
    candidatos: list[Candidato] = field(default_factory=list)
    elegido: Candidato | None = None


@dataclass
class Resultado:
    veredictos: list[Veredicto]
    pasos: list[PasoEjecutado]

    def por_paso(self) -> dict[str, Counter[str]]:
        out: dict[str, Counter[str]] = {p.id: Counter() for p in self.pasos}
        for v in self.veredictos:
            out.setdefault(v.paso or "(global)", Counter())[v.estado] += 1
        return out

    def totales(self) -> Counter[str]:
        return Counter(v.estado for v in self.veredictos)

    def exit_code(self, fail_on: str = "error") -> int:
        t = self.totales()
        if t[Estado.ERROR_DE_NAVEGACION.value] or t[Estado.NO_EJECUTADO.value]:
            return 2
        if t[Estado.ERROR.value]:
            return 1
        if fail_on == "warning" and t[Estado.WARNING.value]:
            return 1
        return 0


# ======================================================================================
def validar(sesion: Sesion, guia: Guia, checks: ChecksConfig | None = None,
            env: dict[str, str] | None = None) -> Resultado:
    checks = checks or ChecksConfig()
    env = env or {}
    veredictos: list[Veredicto] = []

    paginas_por_paso = _vincular_paginas(sesion, guia, veredictos)

    unidades: list[Unidad] = []
    for paso in sesion.pasos:
        if paso.estado == Estado.ERROR_DE_NAVEGACION.value:
            veredictos.append(Veredicto(Estado.ERROR_DE_NAVEGACION.value, "navegacion", paso.id,
                                        "identificador de página", mensaje=paso.error or "",
                                        capturado=paso.identificador.get("url_evaluada"),
                                        esperado=_desc_ident(paso)))
            continue
        if paso.estado == Estado.NO_EJECUTADO.value:
            veredictos.append(Veredicto(Estado.NO_EJECUTADO.value, "navegacion", paso.id,
                                        "paso no ejecutado", mensaje=paso.error or ""))
            continue
        veredictos.append(Veredicto(Estado.OK.value, "navegacion", paso.id, "identificador de página",
                                    mensaje="página identificada",
                                    capturado=paso.url_final, esperado=_desc_ident(paso)))
        bloques: list[tuple[BloqueExpectativas, PaginaEsperada | None]] = [(guia.todas_las_paginas, None)]
        paginas = paginas_por_paso.get(paso.id, [])
        bloques += [(p, p) for p in paginas]
        principal = paginas[0] if paginas else None
        for bloque, pagina in bloques:
            for lista, modulo in LISTAS:
                for i, exp in enumerate(getattr(bloque, lista)):
                    unidades.append(Unidad(exp, lista, modulo, paso, pagina or principal, i))

    ctx_base = Contexto(env=env)
    # ---- pasada 1: selección ----------------------------------------------------------
    for u in unidades:
        u.candidatos = _candidatos(u, sesion)
        _elegir(u, ctx_base, unidades)
        if u.elegido is not None and u.exp.alias:
            ctx_base.capturas[u.exp.alias] = u.elegido.datos

    # ---- pasada 2: evaluación -----------------------------------------------------------
    for u in unidades:
        mod = checks.modulo(u.modulo, u.paso.id)
        if not mod.activo or (mod.vendors and u.exp.vendor and u.exp.vendor not in mod.vendors):
            veredictos.append(_v(u, Estado.NO_VALIDADO, "módulo desactivado: capturado pero no validado"))
            continue
        nuevos = _evaluar(u, ctx_base, sesion)
        veredictos.extend(_aplicar_severidad(nuevos, mod))

    _orden(unidades, checks, veredictos)
    _no_configurados(sesion, unidades, checks, veredictos)
    _consentimiento(sesion, checks, veredictos)

    return Resultado(veredictos=veredictos, pasos=sesion.pasos)


# ======================================================================================
def _desc_ident(paso: PasoEjecutado) -> str:
    d = paso.identificador or {}
    partes = []
    if "url" in d:
        partes.append(f"url={'sí' if d['url'] else 'no'}")
    if "data_layer" in d:
        partes.append(f"data_layer={'sí' if d['data_layer'] else 'no'}")
    return f"modo {d.get('modo', 'todos')}: " + ", ".join(partes) if partes else ""


def _vincular_paginas(sesion: Sesion, guia: Guia, veredictos: list[Veredicto]) -> dict[str, list[PaginaEsperada]]:
    out: dict[str, list[PaginaEsperada]] = {}
    ids = {p.id for p in sesion.pasos}
    for pag in guia.paginas:
        if pag.paso:
            if pag.paso not in ids:
                veredictos.append(Veredicto(Estado.WARNING.value, "guia", None, f"página '{pag.paso}'",
                                            mensaje="la guía referencia un paso que no existe en el proceso"))
                continue
            paso = sesion.paso(pag.paso)
            if pag.identificador_pagina and paso and paso.estado == Estado.OK.value:
                ok, _ = evaluar_identificador(pag.identificador_pagina, paso.url_final or "",
                                              sesion.dl_de(paso.id), paso.dl_estado_final)
                if not ok:
                    veredictos.append(Veredicto(Estado.ERROR.value, "navegacion", paso.id,
                                                "identificador de la guía",
                                                mensaje="el paso no cumple el identificador_pagina declarado en la guía"))
            out.setdefault(pag.paso, []).append(pag)
            continue
        vinculada = False
        for paso in sesion.pasos:
            if paso.estado != Estado.OK.value or pag.identificador_pagina is None:
                continue
            ok, _ = evaluar_identificador(pag.identificador_pagina, paso.url_final or "",
                                          sesion.dl_de(paso.id), paso.dl_estado_final)
            if ok:
                out.setdefault(paso.id, []).append(pag)
                vinculada = True
        if not vinculada:
            veredictos.append(Veredicto(Estado.WARNING.value, "guia", None, "página por identificador",
                                        mensaje="ninguna página del proceso cumple este identificador",
                                        esperado=pag.identificador_pagina.model_dump(exclude_none=True)
                                        if pag.identificador_pagina else None))
    return out


def _candidatos(u: Unidad, sesion: Sesion) -> list[Candidato]:
    exp, paso = u.exp, u.paso
    url_paso = paso.url_final or ""
    if u.lista == "esperado_data_layer":
        res = []
        for e in sesion.dl_de(paso.id):
            if e.tipo == "snapshot" and not exp.match:
                continue
            if exp.evento and e.evento != exp.evento:
                continue
            res.append(_cand_dl(e, paso))
        return [c for c in res if not exp.match or cumple_condicion(exp.match, c.datos, _ctx_match(c))]
    if u.lista in ("esperado_eventos_analitica", "esperado_pixeles_marketing") or (
            u.lista == "esperado_otros" and exp.tipo == "request"):
        vendor = exp.vendor if exp.tipo != "request" else exp.firma
        res = []
        for r in sesion.requests_de(paso.id):
            for h in r.hits:
                if h.vendor != vendor:
                    continue
                if exp.evento and (h.evento or "").lower() != exp.evento.lower():
                    continue
                c = Candidato(f"hit:{h.id}", h.datos, h.ts, r.frame_url or url_paso, paso.dl_estado_final, h)
                if exp.match and not cumple_condicion(exp.match, c.datos, _ctx_match(c)):
                    continue
                res.append(c)
        return res
    if exp.tipo == "cookie":
        return [Candidato(f"cookie:{c['name']}", c, paso.fin, url_paso, paso.dl_estado_final, c)
                for c in paso.cookies if c.get("name") == exp.nombre]
    return []  # pii se evalúa aparte


def _cand_dl(e: DataLayerEvento, paso: PasoEjecutado) -> Candidato:
    estado = dict(paso.dl_estado_final)
    if e.estado is not None:
        estado[e.fuente] = e.estado
    return Candidato(f"dl:{e.id}", e.datos, e.ts, e.url, estado, e)


def _ctx_match(c: Candidato) -> Contexto:
    return Contexto(url=c.url, dl_estado=c.dl_estado)


def _elegir(u: Unidad, ctx: Contexto, unidades: list[Unidad]) -> None:
    if not u.candidatos or u.exp.regla == "prohibido":
        return
    reglas = u.exp.reglas_campos()
    if u.exp.tipo == "cookie" and u.exp.valor is not None:
        reglas = {**reglas, "value": u.exp.valor}
    # con orden_importa se prefiere el primer candidato posterior al anterior emparejado
    minimo_ts = -1.0
    if u.pagina is not None and u.pagina.orden_importa:
        previos = [x for x in unidades if x is not u and x.paso is u.paso and x.lista == u.lista
                   and x.pagina is u.pagina and x.orden < u.orden and x.elegido is not None]
        if previos:
            minimo_ts = max(x.elegido.ts for x in previos)  # type: ignore[union-attr]

    def clave(c: Candidato) -> tuple[int, int, float]:
        cx = Contexto(url=c.url, dl_estado=c.dl_estado, capturas=ctx.capturas, env=ctx.env)
        return (0 if c.ts >= minimo_ts else 1, fallos_de(reglas, c.datos, cx), c.ts)

    u.elegido = min(u.candidatos, key=clave)


def _v(u: Unidad, estado: Estado, mensaje: str, campo: str | None = None, esperado: Any = None,
       capturado: Any = None, evidencia: str | None = None) -> Veredicto:
    etiqueta = u.exp.etiqueta()
    if u.exp.alias:
        etiqueta = f"{etiqueta} [{u.exp.alias}]"
    return Veredicto(estado.value, u.modulo, u.paso.id, etiqueta, campo, esperado, capturado, mensaje, evidencia)


def _evaluar(u: Unidad, ctx_base: Contexto, sesion: Sesion) -> list[Veredicto]:
    exp = u.exp
    if exp.tipo == "pii":
        return _evaluar_pii(u, sesion)
    n = len(u.candidatos)
    card_min = exp.cardinalidad.min if exp.cardinalidad.min is not None else (1 if exp.regla == "obligatorio" else 0)
    card_max = exp.cardinalidad.max

    if exp.regla == "prohibido":
        if n == 0:
            return [_v(u, Estado.OK, "no se disparó (prohibido)")]
        return [_v(u, _sev(exp, Estado.ERROR), "evento prohibido presente", evidencia=c.ref,
                   esperado="(ausente)", capturado=_resumen(c.datos)) for c in u.candidatos]

    if n == 0:
        if exp.regla == "opcional":
            return [_v(u, Estado.WARNING, "evento opcional ausente", esperado="(presente)")]
        return [_v(u, _sev(exp, Estado.ERROR), "esperado y ausente", esperado="(presente)", capturado="(nada)")]

    out: list[Veredicto] = []
    c = u.elegido or u.candidatos[0]
    if n < card_min:
        out.append(_v(u, _sev(exp, Estado.ERROR), f"se esperaban al menos {card_min} y hay {n}",
                      esperado=f">= {card_min}", capturado=n, evidencia=c.ref))
    if card_max is not None and n > card_max:
        out.append(_v(u, _sev(exp, Estado.ERROR), f"duplicado: se esperaban como máximo {card_max} y hay {n}",
                      esperado=f"<= {card_max}", capturado=n,
                      evidencia=", ".join(x.ref for x in u.candidatos)))

    reglas = exp.reglas_campos()
    if exp.tipo == "cookie" and exp.valor is not None:
        reglas = {**reglas, "value": exp.valor}
    ctx = Contexto(url=c.url, dl_estado=c.dl_estado, capturas=ctx_base.capturas, env=ctx_base.env)
    if not reglas:
        out.append(_v(u, Estado.OK, "presente", esperado="(presente)", capturado=_resumen(c.datos), evidencia=c.ref))
    for ruta, regla in reglas.items():
        try:
            resultados = evaluar_campo(ruta, regla, c.datos, ctx)
        except ReglaInvalida as e:
            out.append(_v(u, Estado.ERROR, f"regla inválida: {e}", campo=ruta, evidencia=c.ref))
            continue
        for r in resultados:
            estado = r.estado
            if estado == Estado.ERROR and exp.severidad == "warning":
                estado = Estado.WARNING
            out.append(_v(u, estado, r.mensaje, campo=r.campo, esperado=r.esperado, capturado=r.capturado,
                          evidencia=c.ref))
    return out


def _evaluar_pii(u: Unidad, sesion: Sesion) -> list[Veredicto]:
    patron = re.compile(u.exp.patron or "")
    hallazgos = []
    for r in sesion.requests_de(u.paso.id):
        if not r.vendor:
            continue
        from urllib.parse import unquote_plus

        texto = unquote_plus(r.url) + "\n" + unquote_plus(r.post_data or "")
        m = patron.search(texto)
        if m:
            hallazgos.append((r, m.group(0)))
    if u.exp.regla == "prohibido":
        if not hallazgos:
            return [_v(u, Estado.OK, "sin coincidencias en requests de vendors")]
        return [_v(u, _sev(u.exp, Estado.ERROR), f"PII enviada a {r.vendor_nombre}", esperado="(ausente)",
                   capturado=_enmascarar(txt), evidencia=f"req:{r.id}") for r, txt in hallazgos]
    if hallazgos:
        return [_v(u, Estado.OK, "patrón encontrado", capturado=_enmascarar(hallazgos[0][1]))]
    return [_v(u, _sev(u.exp, Estado.ERROR), "patrón no encontrado en ninguna request de vendor")]


def _enmascarar(s: str) -> str:
    if len(s) <= 4:
        return "***"
    return s[:2] + "***" + s[-2:]


def _sev(exp: Expectativa, estado: Estado) -> Estado:
    return Estado.WARNING if estado == Estado.ERROR and exp.severidad == "warning" else estado


def _aplicar_severidad(vs: list[Veredicto], mod: Modulo) -> list[Veredicto]:
    if mod.severidad_minima == "warning":
        for v in vs:
            if v.estado == Estado.ERROR.value:
                v.estado = Estado.WARNING.value
                v.mensaje += " (rebajado a WARNING por configuración del módulo)"
    return vs


def _resumen(datos: Any, max_len: int = 300) -> Any:
    import json

    try:
        s = json.dumps(datos, ensure_ascii=False, default=str)
    except Exception:
        s = str(datos)
    return s if len(s) <= max_len else s[:max_len] + "…"


# ---- orden ----------------------------------------------------------------------------
def _orden(unidades: list[Unidad], checks: ChecksConfig, veredictos: list[Veredicto]) -> None:
    grupos: dict[tuple[int, str, str], list[Unidad]] = {}
    for u in unidades:
        if u.pagina is None or not u.pagina.orden_importa or u.elegido is None or u.exp.regla == "prohibido":
            continue
        if u.exp not in _exps(u.pagina, u.lista):
            continue  # las de todas_las_paginas no participan en el orden de la página
        grupos.setdefault((id(u.pagina), u.paso.id, u.lista), []).append(u)
    for (_, paso, _lista), us in grupos.items():
        us.sort(key=lambda x: x.orden)
        for a, b in zip(us, us[1:]):
            if not checks.modulo(b.modulo, paso).activo:
                continue
            if b.elegido.ts < a.elegido.ts:  # type: ignore[union-attr]
                veredictos.append(_v(b, Estado.ERROR, f"orden incorrecto: ocurrió antes que '{a.exp.etiqueta()}'",
                                     esperado=f"después de {a.exp.etiqueta()}", evidencia=b.elegido.ref))  # type: ignore[union-attr]


def _exps(pagina: PaginaEsperada, lista: str) -> list[Expectativa]:
    return getattr(pagina, lista)


# ---- capturado sin regla ------------------------------------------------------------------
def _no_configurados(sesion: Sesion, unidades: list[Unidad], checks: ChecksConfig,
                     veredictos: list[Veredicto]) -> None:
    estado_nc = Estado.WARNING if checks.no_configurado == "warning" else Estado.NO_CONFIGURADO
    emparejados: set[str] = set()
    declarados: dict[str, set[str]] = {}
    for u in unidades:
        rutas = set(u.exp.reglas_campos()) | set(u.exp.match)
        for c in u.candidatos:
            emparejados.add(c.ref)
            declarados.setdefault(c.ref, set()).update(rutas)
    modo_campos: dict[str, str] = {}
    for u in unidades:
        if u.pagina is not None:
            modo_campos.setdefault(u.paso.id, u.pagina.campos_no_declarados)

    for paso in sesion.pasos:
        if paso.estado != Estado.OK.value:
            continue
        modo = modo_campos.get(paso.id, "no_configurado")
        if checks.modulo("data_layer", paso.id).activo:
            for e in sesion.dl_de(paso.id):
                if not isinstance(e.datos, dict) or _es_interno(e):
                    continue
                ref = f"dl:{e.id}"
                if ref not in emparejados:
                    veredictos.append(Veredicto(estado_nc.value, "data_layer", paso.id,
                                                f"push '{e.evento or 'sin event'}'",
                                                mensaje="capturado sin regla en la guía",
                                                capturado=_resumen(e.datos), evidencia=ref))
                elif modo != "ignorar":
                    _campos_extra(e.datos, declarados.get(ref, set()), ref, paso.id, "data_layer",
                                  f"push '{e.evento}'", modo, estado_nc, veredictos, raiz=None)
        for r in sesion.requests_de(paso.id):
            for h in r.hits:
                modulo = {"analitica": "analytics_events", "marketing": "marketing_pixels"}.get(h.categoria)
                if modulo is None or not checks.modulo(modulo, paso.id).activo:
                    continue
                ref = f"hit:{h.id}"
                if ref not in emparejados:
                    veredictos.append(Veredicto(estado_nc.value, modulo, paso.id,
                                                f"{h.vendor} {h.evento or ''}".strip(),
                                                mensaje="capturado sin regla en la guía",
                                                capturado=_resumen(h.datos), evidencia=ref))
                elif modo != "ignorar":
                    _campos_extra(h.datos, declarados.get(ref, set()), ref, paso.id, modulo,
                                  f"{h.vendor} {h.evento or ''}".strip(), modo, estado_nc, veredictos,
                                  raiz=("params", "cd", "items", "user", "properties", "custom_data"))


def _es_interno(e: DataLayerEvento) -> bool:
    ev = e.evento or ""
    if ev.startswith("gtm.") or ev.startswith("gtag."):
        return True
    # limpiezas tipo {ecommerce: null}
    return isinstance(e.datos, dict) and "event" not in e.datos and all(v is None for v in e.datos.values())


def _norm(ruta: str) -> str:
    return re.sub(r"\[(\d+|\*)\]", "[]", ruta)


def _campos_extra(datos: Any, declarados: set[str], ref: str, paso: str, modulo: str, etiqueta: str,
                  modo: str, estado_nc: Estado, veredictos: list[Veredicto], raiz: tuple[str, ...] | None) -> None:
    decl = {_norm(d) for d in declarados} | {"event"}
    extra = []
    for hoja in rutas_hoja(datos):
        if raiz and not hoja.split(".")[0].split("[")[0] in raiz:
            continue
        n = _norm(hoja)
        if any(n == d or n.startswith(d + ".") or n.startswith(d + "[") for d in decl):
            continue
        extra.append(hoja)
    if not extra:
        return
    estado = Estado.WARNING if modo == "warning" else estado_nc
    mostrados = extra[:15]
    veredictos.append(Veredicto(estado.value, modulo, paso, etiqueta, mensaje=f"{len(extra)} campos sin regla",
                                capturado=", ".join(mostrados) + (" …" if len(extra) > 15 else ""), evidencia=ref))


# ---- consentimiento -------------------------------------------------------------------------
def _consentimiento(sesion: Sesion, checks: ChecksConfig, veredictos: list[Veredicto]) -> None:
    if not checks.consent.activo and not any(
            (pp.consent and pp.consent.activo) for pp in checks.por_paso.values()):
        return
    hits = [(r, h) for r in sesion.requests for h in r.hits if h.categoria == "marketing"]
    modo = checks.consent.modo

    if modo in ("antes_de_consentir", "ambos"):
        ts_consent = next((p.consentimiento_ts for p in sesion.pasos if p.consentimiento_ts), None)
        permitidos = set(checks.consent.vendors_permitidos_sin_consentimiento)
        if ts_consent is None:
            veredictos.append(Veredicto(Estado.NO_VALIDADO.value, "consent", None, "píxeles antes del consentimiento",
                                        mensaje="la sesión no registró ningún click en el banner de consentimiento"))
        else:
            previos = [(r, h) for r, h in hits if h.ts < ts_consent and h.vendor not in permitidos]
            for r, h in previos:
                if not checks.modulo("consent", h.paso).activo:
                    continue
                veredictos.append(Veredicto(Estado.ERROR.value, "consent", h.paso, f"{h.vendor} {h.evento or ''}".strip(),
                                            mensaje="píxel de marketing disparado antes del consentimiento",
                                            esperado="después del click de consentimiento",
                                            capturado=f"{int(ts_consent - h.ts)} ms antes", evidencia=f"hit:{h.id}"))
            if not previos:
                veredictos.append(Veredicto(Estado.OK.value, "consent", None, "píxeles antes del consentimiento",
                                            mensaje="ningún píxel de marketing antes del click de consentimiento"))

    if modo in ("estado_por_evento", "ambos"):
        cambios = _estados_consent(sesion.data_layer)
        if not cambios:
            return
        for r, h in hits:
            if not checks.modulo("consent", h.paso).activo:
                continue
            estado = _estado_en(cambios, h.ts)
            if estado.get("ad_storage") == "denied":
                veredictos.append(Veredicto(Estado.ERROR.value, "consent", h.paso, f"{h.vendor} {h.evento or ''}".strip(),
                                            mensaje="píxel de marketing con ad_storage=denied",
                                            esperado="ad_storage=granted", capturado=estado, evidencia=f"hit:{h.id}"))


def _estados_consent(eventos: Iterable[DataLayerEvento]) -> list[tuple[float, dict[str, Any]]]:
    out: list[tuple[float, dict[str, Any]]] = []
    actual: dict[str, Any] = {}
    for e in sorted(eventos, key=lambda x: x.ts):
        d = e.datos
        if isinstance(d, dict) and all(k.isdigit() for k in d):
            d = [d[k] for k in sorted(d, key=int)]
        if isinstance(d, list) and len(d) >= 3 and d[0] == "consent" and isinstance(d[2], dict):
            actual = {**actual, **d[2]}
            out.append((e.ts, dict(actual)))
    return out


def _estado_en(cambios: list[tuple[float, dict[str, Any]]], ts: float) -> dict[str, Any]:
    estado: dict[str, Any] = {}
    for t, s in cambios:
        if t <= ts:
            estado = s
    return estado
