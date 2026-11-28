"""Persistencia del artefacto de sesión: run.json (completo) y run.db (SQLite consultable)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from ..modelos import Sesion, Veredicto

ESQUEMA = """
CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, proceso TEXT, inicio REAL, fin REAL,
                                 navegador TEXT, sesion_json TEXT);
CREATE TABLE IF NOT EXISTS pasos (run_id TEXT, id TEXT, nombre TEXT, estado TEXT, url_final TEXT,
                                  inicio REAL, fin REAL, error TEXT, identificador TEXT, cookies TEXT);
CREATE TABLE IF NOT EXISTS data_layer (run_id TEXT, id INTEGER, paso TEXT, fuente TEXT, indice INTEGER,
                                       tipo TEXT, evento TEXT, ts REAL, url TEXT, datos TEXT, estado TEXT);
CREATE TABLE IF NOT EXISTS requests (run_id TEXT, id INTEGER, paso TEXT, ts REAL, url TEXT, metodo TEXT,
                                     tipo_recurso TEXT, status INTEGER, fallo TEXT, vendor TEXT,
                                     categoria TEXT, post_data TEXT, headers TEXT);
CREATE TABLE IF NOT EXISTS hits (run_id TEXT, id TEXT, request_id INTEGER, paso TEXT, ts REAL,
                                 vendor TEXT, categoria TEXT, evento TEXT, datos TEXT);
CREATE TABLE IF NOT EXISTS veredictos (run_id TEXT, estado TEXT, modulo TEXT, paso TEXT, expectativa TEXT,
                                       campo TEXT, esperado TEXT, capturado TEXT, mensaje TEXT, evidencia TEXT);
"""


def _j(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)


def guardar_json(ruta: str | Path, sesion: Sesion, veredictos: list[Veredicto] | None = None,
                 extra: dict[str, Any] | None = None) -> Path:
    p = Path(ruta)
    p.parent.mkdir(parents=True, exist_ok=True)
    datos = {"sesion": sesion.to_dict(), "veredictos": [v.to_dict() for v in (veredictos or [])], **(extra or {})}
    p.write_text(json.dumps(datos, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return p


def guardar_sqlite(ruta: str | Path, sesion: Sesion, veredictos: list[Veredicto] | None = None) -> Path:
    p = Path(ruta)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p)
    try:
        con.executescript(ESQUEMA)
        rid = sesion.run_id
        for tabla in ("runs", "pasos", "data_layer", "requests", "hits", "veredictos"):
            con.execute(f"DELETE FROM {tabla} WHERE run_id = ?", (rid,))
        con.execute("INSERT INTO runs VALUES (?,?,?,?,?,?)",
                    (rid, sesion.proceso, sesion.inicio, sesion.fin, sesion.navegador, _j(sesion.to_dict())))
        con.executemany("INSERT INTO pasos VALUES (?,?,?,?,?,?,?,?,?,?)", [
            (rid, s.id, s.nombre, s.estado, s.url_final, s.inicio, s.fin, s.error, _j(s.identificador), _j(s.cookies))
            for s in sesion.pasos])
        con.executemany("INSERT INTO data_layer VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
            (rid, e.id, e.paso, e.fuente, e.indice, e.tipo, e.evento, e.ts, e.url, _j(e.datos), _j(e.estado))
            for e in sesion.data_layer])
        con.executemany("INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            (rid, r.id, r.paso, r.ts, r.url, r.metodo, r.tipo_recurso, r.status, r.fallo, r.vendor, r.categoria,
             r.post_data, _j(r.headers)) for r in sesion.requests])
        con.executemany("INSERT INTO hits VALUES (?,?,?,?,?,?,?,?,?)", [
            (rid, h.id, h.request_id, h.paso, h.ts, h.vendor, h.categoria, h.evento, _j(h.datos))
            for r in sesion.requests for h in r.hits])
        con.executemany("INSERT INTO veredictos VALUES (?,?,?,?,?,?,?,?,?,?)", [
            (rid, v.estado, v.modulo, v.paso, v.expectativa, v.campo, _j(v.esperado), _j(v.capturado), v.mensaje,
             v.evidencia) for v in (veredictos or [])])
        con.commit()
    finally:
        con.close()
    return p


def cargar_sesion(ruta: str | Path, run_id: str | None = None) -> Sesion:
    p = Path(ruta)
    if p.suffix == ".db":
        con = sqlite3.connect(p)
        try:
            if run_id:
                fila = con.execute("SELECT sesion_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            else:
                fila = con.execute("SELECT sesion_json FROM runs ORDER BY inicio DESC LIMIT 1").fetchone()
        finally:
            con.close()
        if not fila:
            raise ValueError(f"no hay ejecuciones en {p}")
        return Sesion.from_dict(json.loads(fila[0]))
    datos = json.loads(p.read_text(encoding="utf-8"))
    return Sesion.from_dict(datos["sesion"] if "sesion" in datos else datos)
