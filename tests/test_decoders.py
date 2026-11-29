"""Decoders y catálogo de vendors."""
from trackaudit.config.checks import FirmaVendor
from trackaudit.modelos import RequestCapturada
from trackaudit.vendors import Catalogo
from trackaudit.vendors.decoders.ga4 import decode_ga4, parsear_item
from trackaudit.vendors.decoders.meta import decode_meta


def req(url, metodo="GET", body=None):
    return RequestCapturada(id=1, paso="p", cdp_id="1", ts=0, url=url, metodo=metodo, post_data=body)


def test_ga4_query_y_batch_en_body():
    url = "https://region1.google-analytics.com/g/collect?v=2&tid=G-ABC&cid=1.2&dl=https%3A%2F%2Ft.test%2F&en=page_view&ep.page_type=home"
    body = "en=view_item&cu=EUR&epn.value=19.9&pr1=idSKU-1~nmCamiseta~pr19.9~qt1~vaM\nen=scroll&epn.percent_scrolled=90"
    hits = decode_ga4(url, "POST", body)
    assert [h[0] for h in hits] == ["view_item", "scroll"]
    vi = hits[0][1]
    assert vi["tid"] == "G-ABC" and vi["dl"] == "https://t.test/"
    assert vi["params"] == {"page_type": "home", "currency": "EUR", "value": 19.9}
    assert vi["items"] == [{"item_id": "SKU-1", "item_name": "Camiseta", "price": 19.9, "quantity": 1, "item_variant": "M"}]
    assert hits[1][1]["params"]["percent_scrolled"] == 90


def test_ga4_item_con_parametros_custom():
    assert parsear_item("idA~k0color~v0rojo") == {"item_id": "A", "color": "rojo"}


def test_meta_corchetes_y_json():
    url = "https://www.facebook.com/tr/?id=123&ev=AddToCart&eid=e1&cd[value]=19.9&cd[content_ids]=%5B%22SKU-1%22%5D"
    (ev, d), = decode_meta(url, "GET", None)
    assert ev == "AddToCart" and d["eid"] == "e1"
    assert d["cd"] == {"value": "19.9", "content_ids": ["SKU-1"]}


def test_catalogo_clasifica_builtin():
    cat = Catalogo()
    casos = {
        "https://region1.google-analytics.com/g/collect?v=2&en=page_view": ("ga4", "page_view"),
        "https://sgtm.midominio.com/g/collect?v=2&en=purchase": ("ga4", "purchase"),
        "https://www.facebook.com/tr/?id=1&ev=PageView": ("meta", "PageView"),
        "https://www.googleadservices.com/pagead/conversion/123/?label=abc&value=1": ("google_ads", "conversion"),
        "https://googleads.g.doubleclick.net/pagead/viewthroughconversion/123/?x=1": ("google_ads", "remarketing"),
        "https://px.ads.linkedin.com/collect?pid=1&conversionId=2": ("linkedin", "conversion"),
        "https://metrics.tienda.com/b/ss/rsid1/1/JS-2.22/s123?pageName=home&events=prodView": ("adobe_analytics", "pageview"),
        "https://www.googletagmanager.com/gtm.js?id=GTM-X": ("gtm", None),
    }
    for url, (vendor, evento) in casos.items():
        r = cat.clasificar(req(url))
        assert r.vendor == vendor, url
        assert r.hits[0].evento == evento, url


def test_tiktok_json_body():
    r = Catalogo().clasificar(req("https://analytics.tiktok.com/api/v2/pixel", "POST",
                                  '{"event":"AddToCart","event_id":"x","properties":{"value":1}}'))
    assert r.vendor == "tiktok" and r.hits[0].evento == "AddToCart" and r.hits[0].datos["properties"]["value"] == 1


def test_request_no_vendor():
    assert Catalogo().clasificar(req("https://cdn.tienda.test/app.js")).vendor is None


def test_vendor_custom_y_override():
    custom = [
        FirmaVendor.model_validate({"id": "sgtm_capi", "nombre": "CAPI", "categoria": "server_side",
                                    "match": {"dominio": "^sgtm\\.t\\.test$", "path": "^/capi", "metodo": "POST"},
                                    "decoder": "json", "evento_desde": "event_name"}),
        FirmaVendor.model_validate({"id": "meta", "nombre": "Meta propio", "categoria": "marketing",
                                    "match": {"dominio": "facebook\\.com$", "path": "^/tr"}, "decoder": "meta"}),
    ]
    cat = Catalogo(custom)
    r = cat.clasificar(req("https://sgtm.t.test/capi", "POST", '{"event_name":"Purchase","event_id":"O1"}'))
    assert (r.vendor, r.categoria, r.hits[0].evento) == ("sgtm_capi", "server_side", "Purchase")
    assert cat.clasificar(req("https://sgtm.t.test/capi", "GET")).vendor is None  # método no encaja
    assert cat.por_id("meta").nombre == "Meta propio"
