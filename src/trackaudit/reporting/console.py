"""Resumen en consola por paso con conteo OK / WARNING / ERROR."""
from __future__ import annotations

from rich.console import Console
from rich.table import Table

from ..modelos import Estado, Sesion
from ..validation.engine import Resultado

COLORES = {
    "OK": "green", "WARNING": "yellow", "ERROR": "red", "NO_CONFIGURADO": "cyan",
    "NO_VALIDADO": "bright_black", "ERROR_DE_NAVEGACION": "bold red", "NO_EJECUTADO": "magenta",
}


def imprimir_resumen(sesion: Sesion, res: Resultado, detalle: bool = False, console: Console | None = None) -> None:
    c = console or Console()
    c.print(f"\n[bold]trackaudit[/] · {sesion.proceso} · run {sesion.run_id} · {sesion.navegador or ''}")
    t = Table(show_lines=False)
    t.add_column("Paso")
    t.add_column("Navegación")
    for col in ("OK", "WARNING", "ERROR", "NO_CONFIGURADO", "NO_VALIDADO"):
        t.add_column(col, justify="right", style=COLORES[col])
    t.add_column("DL", justify="right")
    t.add_column("Hits", justify="right")
    conteo = res.por_paso()
    for p in sesion.pasos:
        n = conteo.get(p.id, {})
        nav = f"[{COLORES.get(p.estado, 'white')}]{p.estado}[/]"
        t.add_row(f"{p.id}\n[dim]{p.nombre}[/]", nav,
                  *[str(n.get(col, 0)) for col in ("OK", "WARNING", "ERROR", "NO_CONFIGURADO", "NO_VALIDADO")],
                  str(len(sesion.dl_de(p.id))), str(len(sesion.hits_de(p.id))))
    c.print(t)
    tot = res.totales()
    c.print("Total: " + "  ".join(f"[{COLORES[k]}]{k} {tot.get(k, 0)}[/]" for k in COLORES if tot.get(k)))
    problemas = [v for v in res.veredictos if v.estado in (Estado.ERROR.value, Estado.ERROR_DE_NAVEGACION.value)
                 or (detalle and v.estado == Estado.WARNING.value)]
    if problemas:
        c.print("\n[bold]Detalle de errores" + (" y warnings" if detalle else "") + ":[/]")
        for v in problemas[:200]:
            campo = f" · {v.campo}" if v.campo else ""
            c.print(f"  [{COLORES[v.estado]}]{v.estado}[/] [{v.paso}] {v.modulo} · {v.expectativa}{campo}: "
                    f"{v.mensaje}" + (f" (esperado {v.esperado!r}, capturado {v.capturado!r})"
                                      if v.esperado is not None or v.capturado is not None else ""),
                    highlight=False, soft_wrap=True)
