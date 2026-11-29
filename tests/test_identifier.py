"""Identificador de página por URL y por data layer."""
from trackaudit.config.process import IdentificadorPagina
from trackaudit.modelos import DataLayerEvento
from trackaudit.validation.identifier import cumple_url, evaluar_identificador, template_a_regex


def ident(d):
    return IdentificadorPagina.model_validate(d)


def ev(datos, fuente="dataLayer", i=1):
    return DataLayerEvento(id=i, paso="p", fuente=fuente, indice=i, tipo="push", ts=0, url="", datos=datos)


def test_url_regex():
    i = ident({"url": {"regex": "/checkout/step-2$"}})
    assert evaluar_identificador(i, "https://t.test/checkout/step-2", [], {})[0]
    assert not evaluar_identificador(i, "https://t.test/checkout/step-1", [], {})[0]


def test_url_template():
    assert template_a_regex("/producto/{slug}").startswith("/producto/")
    i = ident({"url": {"template": "/producto/{slug}"}})
    assert cumple_url(i.url, "https://t.test/producto/camiseta?x=1")
    assert not cumple_url(i.url, "https://t.test/producto/camiseta/opiniones")


def test_data_layer_push():
    i = ident({"data_layer": {"fuente": "dataLayer", "ambito": "push", "condicion": {"event": "pageView", "page.name": "checkout"}}})
    ok, det = evaluar_identificador(i, "https://t.test/", [ev({"event": "pageView", "page": {"name": "checkout"}}, i=7)], {})
    assert ok and det["dl_evento"] == 7
    assert not evaluar_identificador(i, "https://t.test/", [ev({"event": "pageView", "page": {"name": "home"}})], {})[0]


def test_data_layer_otra_fuente_no_cuenta():
    i = ident({"data_layer": {"fuente": "adobeDataLayer", "condicion": {"event": "pageView"}}})
    assert not evaluar_identificador(i, "", [ev({"event": "pageView"}, fuente="dataLayer")], {})[0]


def test_data_layer_estado_acumulado():
    i = ident({"data_layer": {"fuente": "dataLayer", "ambito": "estado", "condicion": {"page_type": "checkout_shipping"}}})
    assert evaluar_identificador(i, "", [], {"dataLayer": {"page_type": "checkout_shipping"}})[0]
    assert not evaluar_identificador(i, "", [], {"dataLayer": {"page_type": "cart"}})[0]


def test_modos_todos_y_cualquiera():
    base = {"url": {"regex": "/gracias"}, "data_layer": {"condicion": {"event": "lead"}}}
    eventos = [ev({"event": "lead"})]
    assert not evaluar_identificador(ident(base), "https://t.test/form", eventos, {})[0]
    assert evaluar_identificador(ident({**base, "modo": "cualquiera"}), "https://t.test/form", eventos, {})[0]
