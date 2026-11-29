"""Carga de YAML/JSON, sustitución de ${env.X} y validación con Pydantic."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Mapping

import yaml
from pydantic import BaseModel, ValidationError

from .checks import RunConfig
from .expectations import Guia
from .process import Proceso


class ConfigError(Exception):
    """Configuración inválida (exit code 3)."""


_ENV_RE = re.compile(r"\$\{env\.([A-Za-z_][A-Za-z0-9_]*)\}")


def leer_fichero(ruta: str | Path) -> Any:
    p = Path(ruta)
    if not p.exists():
        raise ConfigError(f"no existe el fichero: {p}")
    texto = p.read_text(encoding="utf-8")
    try:
        if p.suffix.lower() == ".json":
            return json.loads(texto)
        return yaml.safe_load(texto)
    except (yaml.YAMLError, json.JSONDecodeError) as e:
        raise ConfigError(f"{p}: no se puede parsear: {e}") from e


def sustituir_env(obj: Any, entorno: Mapping[str, str]) -> Any:
    """Sustituye ${env.X} en todas las cadenas. Las variables desconocidas se dejan tal cual."""
    if isinstance(obj, str):
        return _ENV_RE.sub(lambda m: str(entorno.get(m.group(1), os.environ.get(m.group(1), m.group(0)))), obj)
    if isinstance(obj, list):
        return [sustituir_env(x, entorno) for x in obj]
    if isinstance(obj, dict):
        return {k: sustituir_env(v, entorno) for k, v in obj.items()}
    return obj


def entorno_efectivo(extra: Mapping[str, str] | None = None, env_file: str | None = None) -> dict[str, str]:
    """Precedencia: entorno real del proceso > `entorno` de run.yaml > --env-file."""
    env: dict[str, str] = {}
    if env_file:
        for linea in Path(env_file).read_text(encoding="utf-8").splitlines():
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    if extra:
        env.update({k: str(v) for k, v in extra.items()})
    for k in list(env):
        if k in os.environ:
            env[k] = os.environ[k]
    return env


def _validar(modelo: type[BaseModel], datos: Any, origen: str) -> Any:
    try:
        return modelo.model_validate(datos)
    except ValidationError as e:
        lineas = []
        for err in e.errors():
            loc = ".".join(str(x) for x in err["loc"])
            lineas.append(f"  - {loc or '(raíz)'}: {err['msg']}")
        raise ConfigError(f"{origen}: configuración inválida\n" + "\n".join(lineas)) from e


def cargar_proceso(ruta: str | Path, entorno: Mapping[str, str] | None = None) -> Proceso:
    datos = sustituir_env(leer_fichero(ruta), entorno or {})
    return _validar(Proceso, datos, str(ruta))


def cargar_guia(ruta: str | Path, entorno: Mapping[str, str] | None = None) -> Guia:
    datos = sustituir_env(leer_fichero(ruta), entorno or {})
    return _validar(Guia, datos, str(ruta))


def cargar_run(ruta: str | Path) -> RunConfig:
    datos = leer_fichero(ruta) or {}
    run = _validar(RunConfig, datos, str(ruta))
    base = Path(ruta).parent
    if run.proceso and not Path(run.proceso).is_absolute():
        run.proceso = str((base / run.proceso).resolve())
    if run.guia and not Path(run.guia).is_absolute():
        run.guia = str((base / run.guia).resolve())
    return run


def exportar_json_schema(destino: str | Path) -> list[Path]:
    d = Path(destino)
    d.mkdir(parents=True, exist_ok=True)
    rutas = []
    for nombre, modelo in (("proceso", Proceso), ("guia", Guia), ("run", RunConfig)):
        p = d / f"{nombre}.schema.json"
        p.write_text(json.dumps(modelo.model_json_schema(by_alias=True), indent=2, ensure_ascii=False), encoding="utf-8")
        rutas.append(p)
    return rutas
