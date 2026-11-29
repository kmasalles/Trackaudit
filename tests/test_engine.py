"""Motor de validación sobre sesiones sintéticas."""
from helpers import SesionFalsa, estados, guia

from trackaudit.config.checks import ChecksConfig
from trackaudit.modelos import Estado
from trackaudit.validation import validar

URL_OK = "https://tienda.test/pedido/confirmado?order=ORD-1"


def sesion_compra(meta_eid="ORD-1", tiktok=False):
    s = (SesionFalsa().paso("confirmacion", URL_OK)
         .push("confirmacion", {"event": "purchase", "ecommerce": {"transaction_id": "ORD-1", "value": 50, "currency": "EUR"}}, url=URL_OK)
         .hit("confirmacion", "ga4", "purchase", {"tid": "G-1", "params": {"transaction_id": "ORD-1", "value": 50}})
         .hit("confirmacion", "meta", "Purchase", {"id": "123", "eid": meta_eid, "cd": {"value": "50", "currency": "EUR"}}))
    if tiktok:
        s.hit("confirmacion", "tiktok", "CompletePayment", {"event": "CompletePayment"})
    return s.s


GUIA = guia({"paginas": [{
    "paso": "confirmacion",
    "esperado_data_layer": [{"alias": "dl_purchase", "match": {"event": "purchase"},
                             "campos": {"ecommerce.transaction_id": {"coincide_con_url_parametro": "order"}}}],
    "esperado_eventos_analitica": [{"alias": "ga4_purchase", "vendor": "ga4", "evento": "purchase",
                                    "parametros": {"params.transaction_id": {"ref": "${captura.dl_purchase.ecommerce.transaction_id}"}}}],
    "esperado_pixeles_marketing": [
        {"vendor": "meta", "evento": "Purchase",
         "parametros": {"eid": {"ref": "${captura.ga4_purchase.params.transaction_id}"},
                        "cd.value": {"ref": "${captura.dl_purchase.ecommerce.value}"}}},
        {"vendor": "tiktok", "regla": "prohibido"},
    ],
}]})


def test_todo_correcto_exit_0():
    res = validar(sesion_compra(), GUIA)
    assert Estado.ERROR.value not in res.totales()
    assert res.exit_code() == 0


def test_referencia_cruzada_transaction_id_meta_distinto():
    res = validar(sesion_compra(meta_eid="OTRO"), GUIA)
    errores = [v for v in res.veredictos if v.estado == "ERROR"]
    assert len(errores) == 1 and errores[0].campo == "eid" and errores[0].esperado == "ORD-1"
    assert res.exit_code() == 1


def test_pixel_prohibido_presente():
    res = validar(sesion_compra(tiktok=True), GUIA)
    assert estados(res, modulo="marketing_pixels", expectativa="tiktok") == ["ERROR"]


def test_evento_esperado_ausente():
    s = SesionFalsa().paso("confirmacion", URL_OK).push("confirmacion", {"event": "purchase", "ecommerce": {"transaction_id": "ORD-1"}}).s
    res = validar(s, GUIA)
    ga4 = [v for v in res.veredictos if v.modulo == "analytics_events"]
    assert ga4[0].estado == "ERROR" and ga4[0].mensaje == "esperado y ausente"


def test_modulo_desactivado_no_valida_pero_captura():
    checks = ChecksConfig.model_validate({"marketing_pixels": False})
    res = validar(sesion_compra(meta_eid="OTRO", tiktok=True), GUIA, checks)
    assert set(estados(res, modulo="marketing_pixels")) == {"NO_VALIDADO"}
    assert res.exit_code() == 0


def test_override_por_paso():
    checks = ChecksConfig.model_validate({"por_paso": {"confirmacion": {"marketing_pixels": False}}})
    res = validar(sesion_compra(tiktok=True), GUIA, checks)
    assert set(estados(res, modulo="marketing_pixels")) == {"NO_VALIDADO"}


def test_severidad_minima_del_modulo():
    checks = ChecksConfig.model_validate({"marketing_pixels": {"activo": True, "severidad_minima": "warning"}})
    res = validar(sesion_compra(tiktok=True), GUIA, checks)
    assert "ERROR" not in estados(res, modulo="marketing_pixels")
    assert res.exit_code() == 0 and res.exit_code("warning") == 1


def test_duplicado_por_cardinalidad():
    g = guia({"paginas": [{"paso": "p", "esperado_eventos_analitica": [
        {"vendor": "ga4", "evento": "purchase", "cardinalidad": {"max": 1}}]}]})
    s = (SesionFalsa().paso("p", "https://t.test/").hit("p", "ga4", "purchase", {})
         .hit("p", "ga4", "purchase", {})).s
    res = validar(s, g)
    assert any(v.estado == "ERROR" and "duplicado" in v.mensaje for v in res.veredictos)


def test_orden_importa():
    g = guia({"paginas": [{"paso": "p", "orden_importa": True, "esperado_data_layer": [
        {"match": {"event": "add_to_cart"}}, {"match": {"event": "view_cart"}}]}]})
    bien = SesionFalsa().paso("p", "https://t.test/").push("p", {"event": "add_to_cart"}).push("p", {"event": "view_cart"}).s
    mal = SesionFalsa().paso("p", "https://t.test/").push("p", {"event": "view_cart"}).push("p", {"event": "add_to_cart"}).s
    assert not any("orden" in v.mensaje for v in validar(bien, g).veredictos)
    assert any(v.estado == "ERROR" and "orden" in v.mensaje for v in validar(mal, g).veredictos)


def test_capturado_sin_regla_es_no_configurado():
    g = guia({"paginas": [{"paso": "p", "campos_no_declarados": "ignorar",
                           "esperado_data_layer": [{"match": {"event": "a"}}]}]})
    s = SesionFalsa().paso("p", "https://t.test/").push("p", {"event": "a"}).push("p", {"event": "b"}).hit("p", "meta", "PageView", {}).s
    res = validar(s, g)
    nc = [v for v in res.veredictos if v.estado == "NO_CONFIGURADO"]
    assert {v.expectativa for v in nc} == {"push 'b'", "meta PageView"}
    assert res.exit_code() == 0


def test_identificador_por_data_layer_en_la_guia():
    g = guia({"paginas": [{"identificador_pagina": {"data_layer": {"condicion": {"page.type": "lead_thanks"}, "ambito": "estado"}},
                           "esperado_data_layer": [{"match": {"event": "generate_lead"}}]}]})
    s = (SesionFalsa().paso("form", "https://t.test/", dl_estado={"dataLayer": {"page": {"type": "lead_form"}}})
         .paso("gracias", "https://t.test/", dl_estado={"dataLayer": {"page": {"type": "lead_thanks"}}})
         .push("gracias", {"event": "generate_lead"})).s
    res = validar(s, g)
    assert estados(res, modulo="data_layer", paso="gracias") == ["OK"]
    assert estados(res, modulo="data_layer", paso="form") == []


def test_error_de_navegacion_exit_2():
    s = SesionFalsa().paso("p1", "https://t.test/", estado="ERROR_DE_NAVEGACION").paso("p2", "", estado="NO_EJECUTADO").s
    res = validar(s, GUIA)
    assert estados(res, modulo="navegacion") == ["ERROR_DE_NAVEGACION", "NO_EJECUTADO"]
    assert res.exit_code() == 2


def test_cookie_y_pii():
    g = guia({"paginas": [{"paso": "p", "esperado_otros": [
        {"tipo": "cookie", "nombre": "_ga", "valor": {"regex": "^GA1\\."}},
        {"tipo": "cookie", "nombre": "_fbp"},
        {"tipo": "pii", "regla": "prohibido", "patron": "[\\w.+-]+@[\\w-]+\\.[\\w.]+"}]}]})
    s = SesionFalsa().paso("p", "https://t.test/", cookies=[{"name": "_ga", "value": "GA1.1.123"}]).hit("p", "meta", "Lead", {}).s
    s.requests[0].url = "https://www.facebook.com/tr/?id=1&ev=Lead&ud[em]=ana%40correo.es"
    res = validar(s, g)
    otros = {v.expectativa: v.estado for v in res.veredictos if v.modulo == "otros"}
    assert otros == {"cookie _ga": "OK", "cookie _fbp": "ERROR", "PII prohibida": "ERROR"}


def test_consentimiento_antes_del_click():
    checks = ChecksConfig.model_validate({"consent": {"activo": True, "modo": "antes_de_consentir"}})
    s = SesionFalsa().paso("p", "https://t.test/", consentimiento_ts=1015).hit("p", "meta", "PageView", {}).s
    res = validar(s, guia({}), checks)
    assert estados(res, modulo="consent") == ["ERROR"]


def test_consentimiento_estado_por_evento():
    checks = ChecksConfig.model_validate({"consent": {"activo": True, "modo": "estado_por_evento"}})
    s = (SesionFalsa().paso("p", "https://t.test/")
         .push("p", ["consent", "default", {"ad_storage": "denied"}])
         .hit("p", "meta", "PageView", {})
         .push("p", ["consent", "update", {"ad_storage": "granted"}])
         .hit("p", "meta", "ViewContent", {})).s
    res = validar(s, guia({}), checks)
    errores = [v for v in res.veredictos if v.modulo == "consent"]
    assert len(errores) == 1 and errores[0].expectativa == "meta PageView"
