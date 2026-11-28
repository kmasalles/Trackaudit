"""Tests end-to-end: Chromium real + web de demo local."""
import asyncio
import shutil
from pathlib import Path

import pytest
import yaml

from trackaudit.capture import CaptureBus, DataLayerCollector, NetworkCollector
from trackaudit.cli import main
from trackaudit.config.process import DataLayerDef
from trackaudit.modelos import Sesion
from trackaudit.vendors import Catalogo

pytestmark = pytest.mark.e2e
EJ = Path(__file__).resolve().parent.parent / "examples"

PAGINA = """<!doctype html><html><head><script>
window.dataLayer = [{event: 'previo', n: 1}];               // push anterior a cualquier contenedor
dataLayer.push({event: 'gtm.js'});
var orig = dataLayer.push;                                  // contenedor que sustituye push, como GTM
dataLayer.push = function () { window.vistos = (window.vistos || 0) + 1; return orig.apply(dataLayer, arguments); };
dataLayer.push({event: 'page_view', page: {type: 'home'}});
dataLayer.push({page: {name: 'home'}});
navigator.sendBeacon('https://region1.google-analytics.com/g/collect?v=2&tid=G-1&en=page_view', 'en=scroll');
window.digitalData = {page: {id: 1}};
setTimeout(function(){ window.digitalData.page.id = 2; }, 300);
</script></head><body>ok</body></html>"""


async def _capturar(url):
    from playwright.async_api import async_playwright
    import os

    sesion = Sesion(run_id="t", proceso="t", inicio=0)
    bus = CaptureBus(sesion)
    bus.iniciar_paso("p")
    async with async_playwright() as pw:
        b = await pw.chromium.launch(executable_path=os.environ.get("TRACKAUDIT_CHROMIUM_PATH"))
        ctx = await b.new_context()
        await ctx.route("https://region1.google-analytics.com/**", lambda r: r.fulfill(status=204, body=""))
        await ctx.route("https://test.local/", lambda r: r.fulfill(status=200, body=PAGINA, content_type="text/html"))
        dl = DataLayerCollector(bus, [DataLayerDef(nombre="dataLayer", tipo="gtm"), DataLayerDef(nombre="digitalData", tipo="objeto")])
        await dl.instalar(ctx)
        page = await ctx.new_page()
        red = NetworkCollector(bus, Catalogo())
        await red.instalar(ctx, page)
        await page.goto(url)
        await page.wait_for_timeout(800)
        vistos = await page.evaluate("window.vistos")
        await dl.drenar(page)
        await red.cerrar()
        await b.close()
    return sesion, vistos


def test_captura_data_layer_y_red():
    sesion, vistos = asyncio.run(_capturar("https://test.local/"))
    dl = [e for e in sesion.data_layer if e.fuente == "dataLayer"]
    assert [e.evento for e in dl] == ["previo", "gtm.js", "page_view", None]
    assert [e.tipo for e in dl] == ["pre", "push", "push", "push"]
    assert dl[-1].estado == {"event": "page_view", "n": 1, "page": {"type": "home", "name": "home"}}
    assert vistos == 2  # la cadena de push del "contenedor" sigue funcionando
    dd = [e.datos for e in sesion.data_layer if e.fuente == "digitalData"]
    assert dd[0] == {"page": {"id": 1}} and dd[-1] == {"page": {"id": 2}}
    ga4 = [r for r in sesion.requests if r.vendor == "ga4"]
    assert len(ga4) == 1 and ga4[0].hits[0].evento == "scroll" and ga4[0].tipo_recurso == "Ping"


def _run(ejemplo, demo_url, tmp_path, *extra):
    return main(["run", str(EJ / ejemplo / "run.yaml"), "--set", f"BASE_URL={demo_url}",
                 "--out", str(tmp_path / ejemplo), *extra])


@pytest.mark.parametrize("ejemplo", ["ecommerce_ga4_meta", "leadgen_dl_identifier"])
def test_ejemplos_pasan(ejemplo, demo_url, tmp_path):
    assert _run(ejemplo, demo_url, tmp_path) == 0
    for f in ("report.html", "run.json", "run.db"):
        assert (tmp_path / ejemplo / f).exists()


def test_guia_rota_da_exit_1_y_se_puede_revalidar(demo_url, tmp_path):
    destino = tmp_path / "copia"
    shutil.copytree(EJ / "ecommerce_ga4_meta", destino)
    g = yaml.safe_load((destino / "guia.yaml").read_text(encoding="utf-8"))
    g["paginas"][1]["esperado_data_layer"][0]["campos"]["ecommerce.currency"] = "USD"
    (destino / "guia.yaml").write_text(yaml.safe_dump(g, allow_unicode=True), encoding="utf-8")
    code = main(["run", str(destino / "run.yaml"), "--set", f"BASE_URL={demo_url}", "--out", str(tmp_path / "r")])
    assert code == 1
    # revalidar la sesión guardada contra la guía original, sin navegar
    assert main(["validate", str(tmp_path / "r" / "run.json"), "--spec", str(EJ / "ecommerce_ga4_meta" / "guia.yaml"),
                 "--config", str(EJ / "ecommerce_ga4_meta" / "run.yaml"), "--out", str(tmp_path / "rv")]) == 0


def test_selector_inexistente_da_error_de_navegacion(demo_url, tmp_path):
    destino = tmp_path / "copia"
    shutil.copytree(EJ / "leadgen_dl_identifier", destino)
    p = yaml.safe_load((destino / "proceso.yaml").read_text(encoding="utf-8"))
    p["pasos"][1]["acciones"][-1]["selector"] = "form#no-existe"
    p["pasos"][1]["timeouts"] = {"accion_ms": 1500, "identificador_ms": 2000}
    (destino / "proceso.yaml").write_text(yaml.safe_dump(p, allow_unicode=True), encoding="utf-8")
    assert main(["run", str(destino / "run.yaml"), "--set", f"BASE_URL={demo_url}", "--out", str(tmp_path / "r")]) == 2
