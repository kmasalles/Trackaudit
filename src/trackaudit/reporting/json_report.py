from __future__ import annotations

from pathlib import Path

from ..modelos import Sesion
from ..storage import guardar_json
from ..validation.engine import Resultado


def generar_json(ruta: str | Path, sesion: Sesion, res: Resultado, fail_on: str = "error") -> Path:
    resumen = {
        "totales": dict(res.totales()),
        "por_paso": {k: dict(v) for k, v in res.por_paso().items()},
        "exit_code": res.exit_code(fail_on),
    }
    return guardar_json(ruta, sesion, res.veredictos, extra={"resumen": resumen})
