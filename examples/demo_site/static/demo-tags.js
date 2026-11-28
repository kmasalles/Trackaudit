/*
 * "Contenedor" de demo: imita lo que haría GTM en una web real.
 * Escucha el dataLayer (sustituyendo su push, igual que GTM) y dispara hits
 * a GA4, Meta Pixel, Google Ads, LinkedIn y a un sGTM ficticio.
 * Los píxeles de marketing esperan al consentimiento (cola + flush).
 */
(function () {
  var GA4_ID = 'G-DEMO12345';
  var META_ID = '712345678901234';
  var GADS_ID = '123456789';
  var GADS_LABEL = 'AbC-D_efG-h12_34-567';
  var LI_PID = '5551234';
  var LI_CONV = '9876543';

  var dl = window.dataLayer = window.dataLayer || [];
  var cid = (localStorage.getItem('demo_cid') || (Math.floor(Math.random() * 1e9) + '.' + Math.floor(Date.now() / 1000)));
  localStorage.setItem('demo_cid', cid);
  var sid = String(Math.floor(Date.now() / 1000));
  var consent = document.cookie.indexOf('demo_consent=granted') !== -1;
  var colaMarketing = [];
  var state = {};

  function qs(o) {
    return Object.keys(o).filter(function (k) { return o[k] !== undefined && o[k] !== null; })
      .map(function (k) { return encodeURIComponent(k) + '=' + encodeURIComponent(o[k]); }).join('&');
  }
  function merge(t, s) { for (var k in s) { t[k] = s[k]; } return t; }

  // ---------------- GA4 ----------------
  function ga4Item(it) {
    var p = [];
    if (it.item_id) p.push('id' + it.item_id);
    if (it.item_name) p.push('nm' + it.item_name);
    if (it.item_brand) p.push('br' + it.item_brand);
    if (it.item_category) p.push('ca' + it.item_category);
    if (it.item_variant) p.push('va' + it.item_variant);
    if (it.price !== undefined) p.push('pr' + it.price);
    if (it.quantity !== undefined) p.push('qt' + it.quantity);
    return p.join('~');
  }
  function ga4(en, params, ecommerce) {
    var q = {
      v: 2, tid: GA4_ID, gtm: '45je4b10', _p: Date.now(), cid: cid, sid: sid, sct: 1, seg: 1,
      gcs: consent ? 'G111' : 'G100', ul: 'es-es', sr: '1366x900',
      dl: location.href, dt: document.title, en: en
    };
    for (var k in (params || {})) {
      var v = params[k];
      if (v === undefined) continue;
      q[(typeof v === 'number' ? 'epn.' : 'ep.') + k] = v;
    }
    if (ecommerce) {
      if (ecommerce.currency) q.cu = ecommerce.currency;
      ['value', 'tax', 'shipping'].forEach(function (k) { if (ecommerce[k] !== undefined) q['epn.' + k] = ecommerce[k]; });
      if (ecommerce.transaction_id) q['ep.transaction_id'] = ecommerce.transaction_id;
      (ecommerce.items || []).forEach(function (it, i) { q['pr' + (i + 1)] = ga4Item(it); });
    }
    navigator.sendBeacon('https://region1.google-analytics.com/g/collect?' + qs(q));
  }

  // ---------------- Meta ----------------
  function meta(ev, cd, eid) {
    var fire = function () {
      var q = { id: META_ID, ev: ev, dl: location.href, rl: document.referrer, if: false, ts: Date.now(), v: '2.9.170', r: 'stable' };
      if (eid) q.eid = eid;
      for (var k in (cd || {})) {
        var v = cd[k];
        q['cd[' + k + ']'] = (typeof v === 'object') ? JSON.stringify(v) : v;
      }
      new Image().src = 'https://www.facebook.com/tr/?' + qs(q);
    };
    if (consent) fire(); else colaMarketing.push(fire);
  }

  function marketing(fn) { if (consent) fn(); else colaMarketing.push(fn); }

  function onConsentGranted() {
    consent = true;
    document.cookie = 'demo_consent=granted; path=/';
    document.cookie = '_ga=GA1.1.' + cid + '; path=/';
    document.cookie = '_fbp=fb.1.' + Date.now() + '.' + Math.floor(Math.random() * 1e9) + '; path=/';
    var c = colaMarketing; colaMarketing = [];
    c.forEach(function (f) { f(); });
  }

  // ---------------- reglas del "contenedor" ----------------
  function procesar(msg) {
    if (!msg) return;
    // gtag('consent', 'update', {...}) llega como arguments
    if (typeof msg === 'object' && msg.length !== undefined && msg[0] === 'consent') {
      if (msg[2] && msg[2].ad_storage === 'granted') onConsentGranted();
      return;
    }
    if (typeof msg !== 'object' || !msg.event) { if (typeof msg === 'object') merge(state, msg); return; }
    if (msg.event.indexOf('gtm.') === 0) return;
    merge(state, msg);
    var ec = msg.ecommerce;
    switch (msg.event) {
      case 'page_view':
        ga4('page_view', { page_type: msg.page_type || (msg.page && msg.page.type) });
        meta('PageView');
        if (state.site === 'seguros') marketing(function () {
          new Image().src = 'https://px.ads.linkedin.com/collect?' + qs({ v: 2, fmt: 'js', pid: LI_PID, time: Date.now(), url: location.href });
        });
        break;
      case 'view_item':
        ga4('view_item', {}, ec);
        meta('ViewContent', { content_ids: ec.items.map(function (i) { return i.item_id; }), content_type: 'product', value: ec.value, currency: ec.currency });
        break;
      case 'add_to_cart':
        ga4('add_to_cart', {}, ec);
        // sin eid: la guía lo marca como recomendado -> WARNING en el informe
        meta('AddToCart', { content_ids: ec.items.map(function (i) { return i.item_id; }), content_type: 'product', value: ec.value, currency: ec.currency });
        break;
      case 'view_cart':
        ga4('view_cart', {}, ec);
        break;
      case 'begin_checkout':
        ga4('begin_checkout', {}, ec);
        meta('InitiateCheckout', { value: ec.value, currency: ec.currency });
        break;
      case 'purchase':
        ga4('purchase', {}, ec);
        meta('Purchase', { value: ec.value, currency: ec.currency, content_ids: ec.items.map(function (i) { return i.item_id; }), content_type: 'product' }, ec.transaction_id);
        marketing(function () {
          new Image().src = 'https://www.googleadservices.com/pagead/conversion/' + GADS_ID + '/?' +
            qs({ label: GADS_LABEL, value: ec.value, currency_code: ec.currency, oid: ec.transaction_id, guid: 'ON', script: 0 });
          fetch('https://sgtm.tienda-demo.com/capi', {
            // text/plain = petición simple: sin preflight CORS
            method: 'POST', keepalive: true, headers: { 'Content-Type': 'text/plain' },
            body: JSON.stringify({ event_name: 'Purchase', event_id: ec.transaction_id, value: ec.value, currency: ec.currency })
          }).catch(function () {});
        });
        break;
      case 'form_start':
        ga4('form_start', { form_id: msg.form && msg.form.id });
        break;
      case 'generate_lead':
        ga4('generate_lead', { lead_id: msg.lead && msg.lead.id, form_id: msg.form && msg.form.id });
        meta('Lead', { content_name: msg.lead && msg.lead.product }, msg.lead && msg.lead.id);
        marketing(function () {
          new Image().src = 'https://px.ads.linkedin.com/collect?' + qs({ v: 2, fmt: 'js', pid: LI_PID, conversionId: LI_CONV, time: Date.now(), url: location.href });
          new Image().src = 'https://www.googleadservices.com/pagead/conversion/' + GADS_ID + '/?' + qs({ label: 'LeAd-LaBeL_1', guid: 'ON', script: 0 });
        });
        break;
    }
  }

  // procesar lo ya pusheado y engancharse a los siguientes pushes (como GTM)
  for (var i = 0; i < dl.length; i++) procesar(dl[i]);
  var original = dl.push;
  dl.push = function () {
    var r = original.apply(dl, arguments);
    for (var j = 0; j < arguments.length; j++) {
      try { procesar(arguments[j]); } catch (e) { console.error(e); }
    }
    return r;
  };
  dl.push({ event: 'gtm.js', 'gtm.start': Date.now() });
  document.addEventListener('DOMContentLoaded', function () { dl.push({ event: 'gtm.dom' }); });
  window.addEventListener('load', function () { dl.push({ event: 'gtm.load' }); });
})();
