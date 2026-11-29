"""Reglas de campo: valor exacto, regex, presencia, tipos, referencias."""
from trackaudit.modelos import Estado
from trackaudit.validation.refs import Contexto
from trackaudit.validation.rules import cumple_condicion, evaluar_campo, valores_iguales

OBJ = {
    "event": "purchase",
    "page_type": "checkout",
    "ecommerce": {
        "transaction_id": "ORD-123",
        "value": 59.8,
        "currency": "EUR",
        "items": [{"item_id": "SKU-000001", "price": 19.9}, {"item_id": "SKU-000002", "price": 39.9}],
    },
    "user": {"email": "x@y.com"},
}
CTX = Contexto(url="https://tienda.test/pedido?order=ORD-123")


def unico(ruta, regla, obj=OBJ, ctx=CTX):
    r = evaluar_campo(ruta, regla, obj, ctx)
    assert len(r) == 1
    return r[0]


def test_valor_exacto_ok_y_error():
    assert unico("page_type", "checkout").estado == Estado.OK
    r = unico("page_type", "home")
    assert r.estado == Estado.ERROR and r.esperado == "home" and r.capturado == "checkout"


def test_valor_exacto_numerico_tolerante():
    assert unico("ecommerce.value", "59.80").estado == Estado.OK
    assert valores_iguales(19.9, "19.9")
    assert valores_iguales(True, "true")
    assert not valores_iguales("19.9", "19.91")


def test_regex():
    assert unico("ecommerce.transaction_id", {"regex": "^ORD-\\d+$"}).estado == Estado.OK
    assert unico("ecommerce.transaction_id", {"regex": "^T-"}).estado == Estado.ERROR


def test_regex_sobre_lista_con_comodin():
    assert unico("ecommerce.items[*].item_id", {"regex": "^SKU-"}).estado == Estado.OK


def test_campo_obligatorio_ausente():
    r = unico("ecommerce.coupon", {"tipo": "string"})
    assert r.estado == Estado.ERROR and "obligatorio ausente" in r.mensaje


def test_campo_opcional_ausente_es_warning():
    assert unico("ecommerce.coupon", {"regla": "opcional"}).estado == Estado.WARNING


def test_campo_prohibido_presente():
    r = unico("user.email", {"regla": "prohibido"})
    assert r.estado == Estado.ERROR and "prohibido" in r.mensaje
    assert unico("user.phone", {"regla": "prohibido"}).estado == Estado.OK


def test_tipo_enum_rango_longitud():
    assert unico("ecommerce.value", {"tipo": "number", "rango": {"min": 0.01}}).estado == Estado.OK
    assert unico("ecommerce.value", {"tipo": "string"}).estado == Estado.ERROR
    assert unico("ecommerce.currency", {"enum": ["EUR", "USD"]}).estado == Estado.OK
    assert unico("ecommerce.currency", {"enum": ["USD"]}).estado == Estado.ERROR
    assert unico("ecommerce.items", {"longitud": {"min": 1, "max": 1}}).estado == Estado.ERROR


def test_severidad_warning_rebaja_el_error():
    assert unico("page_type", {"igual": "home", "severidad": "warning"}).estado == Estado.WARNING


def test_coincide_con_url_parametro():
    assert unico("ecommerce.transaction_id", {"coincide_con_url_parametro": "order"}).estado == Estado.OK
    ctx = Contexto(url="https://tienda.test/pedido?order=OTRO")
    assert unico("ecommerce.transaction_id", {"coincide_con_url_parametro": "order"}, ctx=ctx).estado == Estado.ERROR


def test_referencia_a_otra_captura():
    ctx = Contexto(capturas={"ga4_purchase": {"params": {"transaction_id": "ORD-123"}}})
    meta = {"eid": "ORD-123"}
    assert unico("eid", {"ref": "${captura.ga4_purchase.params.transaction_id}"}, meta, ctx).estado == Estado.OK
    assert unico("eid", {"ref": "${captura.ga4_purchase.params.transaction_id}"}, {"eid": "X"}, ctx).estado == Estado.ERROR


def test_referencia_no_resuelta_es_warning():
    r = unico("eid", {"ref": "${captura.inexistente.x}"}, {"eid": "X"}, Contexto())
    assert r.estado == Estado.WARNING and "no resuelta" in r.mensaje


def test_referencia_lista_con_comodin():
    ctx = Contexto(capturas={"dl": OBJ})
    meta = {"cd": {"content_ids": ["SKU-000001", "SKU-000002"]}}
    assert unico("cd.content_ids", {"ref": "${captura.dl.ecommerce.items[*].item_id}"}, meta, ctx).estado == Estado.OK


def test_referencia_a_data_layer_y_url():
    ctx = Contexto(url="https://tienda.test/x", dl_estado={"dataLayer": {"page_type": "checkout"}})
    assert unico("pt", "${dl.dataLayer.page_type}", {"pt": "checkout"}, ctx).estado == Estado.OK
    assert unico("dl", {"ref": "${url.actual}"}, {"dl": "https://tienda.test/x"}, ctx).estado == Estado.OK


def test_para_cada():
    res = evaluar_campo("ecommerce.items", {"para_cada": {"item_id": {"regex": "^SKU-"}, "price": {"tipo": "number"}}},
                        OBJ, CTX)
    assert len(res) == 4 and all(r.estado == Estado.OK for r in res)
    assert res[0].campo == "ecommerce.items[0].item_id"


def test_cumple_condicion():
    assert cumple_condicion({"event": "purchase", "ecommerce.currency": "EUR"}, OBJ)
    assert not cumple_condicion({"event": "add_to_cart"}, OBJ)
    assert cumple_condicion({"ecommerce.transaction_id": {"regex": "^ORD"}}, OBJ)
