"""CLI de trackaudit.

    trackaudit run run.yaml [--headed] [--disable marketing_pixels] [--step confirmacion:otros=off]
    trackaudit run --process proceso.yaml --spec guia.yaml
    trackaudit validate reports/.../run.json --spec guia.yaml [--config run.yaml]
    trackaudit vendors list [--config run.yaml]
    trackaudit schema export ./schemas
"""
from __future__ import annotations

import argparse
import asyncio
import re
import sys
from datetime import datetime
from pathlib import Path

from rich.console import Console

from .config import ConfigError, cargar_guia, cargar_proceso, cargar_run
from .config.checks import MODULOS, ChecksPaso, Modulo, RunConfig
from .config.loader import entorno_efectivo, exportar_json_schema
from .modelos import Sesion
from .navigation import Runner
from .reporting import generar_html, generar_json, imprimir_resumen
from .storage import cargar_sesion, guardar_sqlite
from .validation import validar
from .vendors import Catalogo

EXIT_CONFIG = 3
console = Console(stderr=False)


def _slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()[:60] or "proceso"


def _aplicar_flags(run: RunConfig, args: argparse.Namespace) -> None:
    for m in args.disable or []:
        if m not in MODULOS:
            raise ConfigError(f"módulo desconocido: {m} (válidos: {', '.join(MODULOS)})")
        getattr(run.checks, m).activo = False
    for m in args.enable or []:
        if m not in MODULOS:
            raise ConfigError(f"módulo desconocido: {m} (válidos: {', '.join(MODULOS)})")
        getattr(run.checks, m).activo = True
    for s in args.step or []:
        m = re.fullmatch(r"([\w\-]+):(\w+)=(on|off)", s)
        if not m or m.group(2) not in MODULOS:
            raise ConfigError(f"--step inválido: '{s}' (formato paso:modulo=on|off)")
        pp = run.checks.por_paso.setdefault(m.group(1), ChecksPaso())
        setattr(pp, m.group(2), Modulo(activo=m.group(3) == "on"))
    if getattr(args, "fail_on", None):
        run.salidas.fail_on = args.fail_on
    for kv in getattr(args, "set", None) or []:
        if "=" not in kv:
            raise ConfigError(f"--set necesita CLAVE=VALOR: {kv}")
        k, v = kv.split("=", 1)
        run.entorno[k] = v


def _dir_salida(run: RunConfig, proceso: str, out: str | None, base: Path) -> Path:
    plantilla = out or run.salidas.dir
    d = plantilla.replace("${fecha}", datetime.now().strftime("%Y%m%d-%H%M%S")).replace("${proceso}", _slug(proceso))
    p = Path(d)
    return p if p.is_absolute() else (base / p)


def _emitir(sesion: Sesion, res, run: RunConfig, destino: Path) -> int:  # type: ignore[no-untyped-def]
    imprimir_resumen(sesion, res, detalle=run.salidas.consola == "detalle", console=console)
    destino.mkdir(parents=True, exist_ok=True)
    if run.salidas.json_:
        generar_json(destino / "run.json", sesion, res, run.salidas.fail_on)
    if run.salidas.sqlite:
        guardar_sqlite(destino / "run.db", sesion, res.veredictos)
    if run.salidas.html:
        generar_html(destino / "report.html", sesion, res)
    console.print(f"\nInformes en [bold]{destino}[/]")
    code = res.exit_code(run.salidas.fail_on)
    console.print(f"exit code {code}")
    return code


def cmd_run(args: argparse.Namespace) -> int:
    base = Path.cwd()
    if args.config:
        run = cargar_run(args.config)
    else:
        run = RunConfig()
    if args.process:
        run.proceso = str(Path(args.process).resolve())
    if args.spec:
        run.guia = str(Path(args.spec).resolve())
    if not run.proceso or not run.guia:
        raise ConfigError("hacen falta proceso y guía (en run.yaml o con --process y --spec)")
    _aplicar_flags(run, args)
    env = entorno_efectivo(run.entorno, args.env_file)
    proceso = cargar_proceso(run.proceso, env)
    guia = cargar_guia(run.guia, env)
    catalogo = Catalogo(run.vendors_custom)
    headless = False if args.headed else None

    def log(x: object) -> None:
        if hasattr(x, "estado"):
            color = "green" if x.estado == "OK" else "red"  # type: ignore[attr-defined]
            console.print(f"  [{color}]●[/] {x.id}: {x.estado} · {x.url_final or ''}")  # type: ignore[attr-defined]
        else:
            console.print(f"  {x}")

    console.print(f"[bold]Ejecutando[/] {proceso.nombre} ({len(proceso.pasos)} pasos)…")
    sesion = asyncio.run(Runner(proceso, run, catalogo, headless=headless, log=log).ejecutar())
    res = validar(sesion, guia, run.checks, env)
    return _emitir(sesion, res, run, _dir_salida(run, proceso.nombre, args.out, base))


def cmd_validate(args: argparse.Namespace) -> int:
    run = cargar_run(args.config) if args.config else RunConfig()
    _aplicar_flags(run, args)
    env = entorno_efectivo(run.entorno, args.env_file)
    sesion = cargar_sesion(args.sesion, args.run_id)
    guia = cargar_guia(args.spec or run.guia or "", env)
    res = validar(sesion, guia, run.checks, env)
    destino = Path(args.out) if args.out else Path(args.sesion).parent / "revalidacion"
    return _emitir(sesion, res, run, destino)


def cmd_vendors(args: argparse.Namespace) -> int:
    run = cargar_run(args.config) if args.config else RunConfig()
    cat = Catalogo(run.vendors_custom)
    from rich.table import Table

    t = Table(title="Catálogo de vendors")
    for c in ("id", "nombre", "categoría", "dominio", "path", "decoder"):
        t.add_column(c)
    for f in cat.listar():
        t.add_row(f.id, f.nombre, f.categoria, f.match.dominio or "*", f.match.path or "*", f.decoder)
    console.print(t)
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    for p in exportar_json_schema(args.destino):
        console.print(f"  {p}")
    return 0


def construir_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="trackaudit", description="Auditoría de tracking web")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def flags(p: argparse.ArgumentParser) -> None:
        p.add_argument("--disable", action="append", metavar="MODULO", help="desactiva la validación de un módulo")
        p.add_argument("--enable", action="append", metavar="MODULO", help="activa un módulo (p. ej. consent)")
        p.add_argument("--step", action="append", metavar="PASO:MODULO=on|off", help="override por paso")
        p.add_argument("--fail-on", choices=["error", "warning"])
        p.add_argument("--env-file")
        p.add_argument("--set", action="append", metavar="CLAVE=VALOR", help="variable para ${env.CLAVE}")
        p.add_argument("--out", help="directorio de salida")

    r = sub.add_parser("run", help="navega el proceso, captura y valida")
    r.add_argument("config", nargs="?", help="run.yaml")
    r.add_argument("--process")
    r.add_argument("--spec")
    r.add_argument("--headed", action="store_true", help="muestra el navegador")
    flags(r)
    r.set_defaults(func=cmd_run)

    v = sub.add_parser("validate", help="revalida una sesión guardada (run.json o run.db) sin navegar")
    v.add_argument("sesion")
    v.add_argument("--spec")
    v.add_argument("--config")
    v.add_argument("--run-id")
    flags(v)
    v.set_defaults(func=cmd_validate)

    ven = sub.add_parser("vendors", help="catálogo de vendors")
    ven.add_argument("accion", choices=["list"])
    ven.add_argument("--config")
    ven.set_defaults(func=cmd_vendors)

    s = sub.add_parser("schema", help="exporta el JSON Schema de los 3 inputs")
    s.add_argument("accion", choices=["export"])
    s.add_argument("destino")
    s.set_defaults(func=cmd_schema)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = construir_parser().parse_args(argv)
    try:
        return int(args.func(args))
    except ConfigError as e:
        console.print(f"[red]Error de configuración:[/] {e}")
        return EXIT_CONFIG


if __name__ == "__main__":
    sys.exit(main())
