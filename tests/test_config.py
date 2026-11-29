"""Carga y validación de los 3 inputs."""
from pathlib import Path

import pytest

from trackaudit.config import ConfigError, cargar_guia, cargar_proceso, cargar_run
from trackaudit.config.loader import exportar_json_schema

EJ = Path(__file__).resolve().parent.parent / "examples"


@pytest.mark.parametrize("ejemplo", ["ecommerce_ga4_meta", "leadgen_dl_identifier"])
def test_ejemplos_validos(ejemplo):
    run = cargar_run(EJ / ejemplo / "run.yaml")
    p = cargar_proceso(run.proceso, run.entorno)
    g = cargar_guia(run.guia, run.entorno)
    assert p.pasos and g.paginas
    assert p.pasos[0].url_inicial.startswith("http://127.0.0.1")


def test_error_legible(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("nombre: x\npasos:\n  - id: a\n    nombre_paso: A\n    url_inicial: https://x\n", encoding="utf-8")
    with pytest.raises(ConfigError) as e:
        cargar_proceso(f)
    assert "identificador_pagina" in str(e.value)


def test_accion_incompleta(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("""
nombre: x
pasos:
  - {id: a, nombre_paso: A, url_inicial: "https://x", identificador_pagina: {url: {regex: "."}}}
  - {id: b, nombre_paso: B, acciones: [{tipo: click}], identificador_pagina: {url: {regex: "."}}}
""", encoding="utf-8")
    with pytest.raises(ConfigError, match="requiere: selector"):
        cargar_proceso(f)


def test_alias_duplicado(tmp_path):
    f = tmp_path / "g.yaml"
    f.write_text("""
nombre: g
paginas:
  - paso: a
    esperado_data_layer: [{alias: x, match: {event: a}}, {alias: x, match: {event: b}}]
""", encoding="utf-8")
    with pytest.raises(ConfigError, match="alias duplicado"):
        cargar_guia(f)


def test_export_schema(tmp_path):
    rutas = exportar_json_schema(tmp_path)
    assert {p.name for p in rutas} == {"proceso.schema.json", "guia.schema.json", "run.schema.json"}
