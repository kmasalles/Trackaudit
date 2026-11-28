/*
 * trackaudit - script de inicialización.
 * Se inyecta con context.add_init_script() ANTES de que se ejecute cualquier
 * script de la página (en todos los frames). Intercepta los data layers
 * configurados y emite cada push hacia Python.
 *
 * __TA_CONFIG__ se sustituye por: {"dataLayers":[{"nombre":"dataLayer","tipo":"gtm"}], "pollMs":250}
 */
(function (cfg) {
  'use strict';
  if (window.__ta_installed) return;
  Object.defineProperty(window, '__ta_installed', { value: true });

  var buffer = [];
  Object.defineProperty(window, '__ta_buffer', { value: buffer });
  var seq = 0;
  var isTop = (function () { try { return window.top === window; } catch (e) { return false; } })();

  // ---- clonado seguro: sin funciones, nodos DOM ni ciclos ----------------------
  function clone(v, depth, seen) {
    if (depth > 25) return '[profundidad máxima]';
    if (v === null || v === undefined) return v === undefined ? null : v;
    var t = typeof v;
    if (t === 'string' || t === 'number' || t === 'boolean') return v;
    if (t === 'bigint') return String(v);
    if (t === 'function') return '[function]';
    if (t === 'symbol') return String(v);
    var tag = Object.prototype.toString.call(v);
    if (typeof Node !== 'undefined' && v instanceof Node) {
      return '[Elemento ' + (v.nodeName || '') + (v.id ? '#' + v.id : '') + ']';
    }
    if (v === window) return '[window]';
    if (tag === '[object Date]') return v.toISOString();
    if (seen.indexOf(v) !== -1) return '[circular]';
    seen.push(v);
    var out;
    if (Array.isArray(v) || tag === '[object Arguments]') {
      out = [];
      for (var i = 0; i < v.length; i++) out.push(clone(v[i], depth + 1, seen));
    } else {
      out = {};
      for (var k in v) {
        if (!Object.prototype.hasOwnProperty.call(v, k)) continue;
        try { out[k] = clone(v[k], depth + 1, seen); } catch (e) { out[k] = '[error]'; }
      }
    }
    seen.pop();
    return out;
  }

  function isPlainObject(o) {
    return o !== null && typeof o === 'object' && !Array.isArray(o);
  }

  // merge recursivo con la semántica del modelo de GTM: objetos se fusionan, arrays se reemplazan
  function merge(target, src) {
    for (var k in src) {
      if (!Object.prototype.hasOwnProperty.call(src, k)) continue;
      var sv = src[k];
      if (isPlainObject(sv) && isPlainObject(target[k])) merge(target[k], sv);
      else target[k] = isPlainObject(sv) ? merge({}, sv) : sv;
    }
    return target;
  }

  function emit(rec) {
    rec.seq = seq++;
    rec.ts = Date.now();
    rec.url = location.href;
    rec.top = isTop;
    var payload;
    try { payload = JSON.stringify(rec); } catch (e) { payload = JSON.stringify({ seq: rec.seq, ts: rec.ts, url: rec.url, fuente: rec.fuente, tipo: rec.tipo, error: String(e) }); }
    if (typeof window.__ta_emit === 'function') {
      try { window.__ta_emit(payload); return; } catch (e) { /* cae al buffer */ }
    }
    buffer.push(payload);
  }

  // ---- data layers tipo array (gtm, adobe_cdl, array_custom) -----------------------
  function instrumentArray(def, arr, state) {
    if (!arr || arr.__ta_wrapped) return arr;
    try { Object.defineProperty(arr, '__ta_wrapped', { value: true }); } catch (e) { return arr; }

    function record(item, index, tipo) {
      var datos = clone(item, 0, []);
      var estado = null;
      if (def.tipo === 'gtm' && isPlainObject(datos)) { merge(state, datos); estado = clone(state, 0, []); }
      else if (def.tipo === 'gtm') { estado = clone(state, 0, []); }
      else if (def.tipo === 'adobe_cdl' && typeof arr.getState === 'function') {
        try { estado = clone(arr.getState(), 0, []); } catch (e) { estado = null; }
      }
      emit({ fuente: def.nombre, tipo: tipo, indice: index, datos: datos, estado: estado });
    }

    // pushes previos a la instrumentación (snippet de GTM, gtm.js...)
    for (var i = 0; i < arr.length; i++) record(arr[i], i, 'pre');

    // Cadena de push: GTM (u otros) asignan su propio push que llama al "anterior",
    // que para ellos es nuestro wrapper (el getter siempre lo devuelve). Con un contador de
    // profundidad cada llamada reentrante baja un eslabón, y solo la llamada externa se registra.
    var base = arr.push;           // push nativo (o el que hubiera al instrumentar)
    var chain = [];                // funciones asignadas por la página, en orden
    var depth = 0;
    function wrapper() {
      var nivel = depth;
      var fn = nivel < chain.length ? chain[chain.length - 1 - nivel] : base;
      if (nivel === 0) {
        var inicio = this.length;
        for (var j = 0; j < arguments.length; j++) {
          try { record(arguments[j], inicio + j, 'push'); } catch (e) { /* nunca romper la página */ }
        }
      }
      depth++;
      try { return fn.apply(this, arguments); } finally { depth--; }
    }
    try {
      Object.defineProperty(arr, 'push', {
        configurable: true,
        enumerable: false,
        get: function () { return wrapper; },
        set: function (fn) { if (typeof fn === 'function' && fn !== wrapper) chain.push(fn); }
      });
    } catch (e) {
      arr.push = wrapper;
    }
    return arr;
  }

  function instrumentGlobalArray(def) {
    var state = {};
    var value = window[def.nombre];
    if (value !== undefined) value = Array.isArray(value) ? instrumentArray(def, value, state) : value;
    try {
      Object.defineProperty(window, def.nombre, {
        configurable: true,
        enumerable: true,
        get: function () { return value; },
        set: function (v) { value = Array.isArray(v) ? instrumentArray(def, v, state) : v; }
      });
    } catch (e) {
      // si la propiedad no es configurable, se intenta por polling
      setInterval(function () { var v = window[def.nombre]; if (Array.isArray(v)) instrumentArray(def, v, state); }, cfg.pollMs || 250);
    }
  }

  // ---- data layers tipo objeto (utag.data, digitalData...): snapshot por cambios ------
  function readPath(path) {
    var parts = path.split('.');
    var cur = window;
    for (var i = 0; i < parts.length; i++) {
      if (cur === null || cur === undefined) return undefined;
      cur = cur[parts[i]];
    }
    return cur;
  }

  function instrumentObject(def) {
    var last = null;
    var n = 0;
    function check() {
      var v = readPath(def.nombre);
      if (v === undefined) return;
      var snap = clone(v, 0, []);
      var s = JSON.stringify(snap);
      if (s !== last) {
        last = s;
        emit({ fuente: def.nombre, tipo: 'snapshot', indice: n++, datos: snap, estado: snap });
      }
    }
    setInterval(check, cfg.pollMs || 250);
    document.addEventListener('DOMContentLoaded', check);
    window.addEventListener('load', check);
    window.addEventListener('pagehide', check);
    // Tealium: snapshot en cada utag.view / utag.link
    var hookTealium = setInterval(function () {
      var u = window.utag;
      if (u && typeof u.view === 'function' && !u.__ta_hooked) {
        u.__ta_hooked = true;
        ['view', 'link'].forEach(function (m) {
          var orig = u[m];
          u[m] = function (data) {
            emit({ fuente: def.nombre, tipo: 'push', indice: n++, datos: clone({ utag: m, data: data }, 0, []), estado: clone(readPath(def.nombre), 0, []) });
            return orig.apply(this, arguments);
          };
        });
        clearInterval(hookTealium);
      }
    }, cfg.pollMs || 250);
  }

  (cfg.dataLayers || []).forEach(function (def) {
    try {
      if (def.tipo === 'objeto' || def.nombre.indexOf('.') !== -1) instrumentObject(def);
      else instrumentGlobalArray(def);
    } catch (e) { /* nunca romper la página */ }
  });
})(__TA_CONFIG__);
