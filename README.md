# trackaudit

Auditoría automatizada de tracking web. `trackaudit` recorre un proceso de varios pasos con Chromium (Playwright), captura **todos** los pushes al data layer y **todas** las requests de analítica y marketing a nivel CDP, y los valida contra una guía de expectativas. Devuelve un informe en consola, un HTML autocontenido, un JSON, una base SQLite y un exit code apto para CI.

```
trackaudit run examples/ecommerce_ga4_meta/run.yaml
```

- [Instalación](#instalación)
- [Inicio rápido con la web de demo](#inicio-rápido-con-la-web-de-demo)
- [Cómo funciona](#cómo-funciona)
- [Input 1: definición del proceso](#input-1-definición-del-proceso)
- [Input 2: guía de expectativas](#input-2-guía-de-expectativas)
- [Input 3: configuración de ejecución y checks](#input-3-configuración-de-ejecución-y-checks)
- [Añadir un vendor custom al catálogo](#añadir-un-vendor-custom-al-catálogo)
- [CLI, salidas y exit codes](#cli-salidas-y-exit-codes)
- [Integración en CI](#integración-en-ci)
- [Límites conocidos](#límites-conocidos)

## Instalación

Requiere Python 3.11 o superior.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
python -m playwright install chromium
```

Si ya tienes un Chromium instalado en otra ruta, indícala con `TRACKAUDIT_CHROMIUM_PATH=/ruta/a/chrome` o con `navegador.ejecutable` en el proceso.

## Inicio rápido con la web de demo

El repositorio incluye una web de demo (tienda y landing de seguros) que hace pushes reales al `dataLayer` y dispara hits a los endpoints reales de GA4, Meta, Google Ads, LinkedIn y a un sGTM ficticio. Los ejemplos usan `navegador.bloquear_vendors: true`, así que esos hits se capturan pero no salen a Internet.

```bash
python examples/demo_site/server.py &                 # http://127.0.0.1:8765
trackaudit run examples/ecommerce_ga4_meta/run.yaml    # (a) e-commerce 4 pasos, GA4 + Meta
trackaudit run examples/leadgen_dl_identifier/run.yaml # (b) lead gen 2 pasos, SPA identificada por data layer
```

Cada ejecución deja `report.html`, `run.json` y `run.db` en `reports/<fecha>_<proceso>/`. El ejemplo e-commerce termina con 3 WARNING intencionados (campos opcionales ausentes y el `eid` de AddToCart, recomendado para deduplicar con CAPI) y exit code 0.

Tests:

```bash
python -m pytest -q            # unitarios + end-to-end (arrancan Chromium y la web de demo)
python -m pytest -q -m "not e2e"
```

## Cómo funciona

```
proceso.yaml   guia.yaml   run.yaml
      \            |          /
       Config (Pydantic): valida antes de abrir el navegador
            |                                   |
  (1) Motor de navegación  --dirige-->  Chromium + sesión CDP
      runner, acciones, guards            init script (proxy de push) / Network.*
            ^                                   |
            |  espera del identificador          v
            +----------------------  (2) CaptureBus  <--  (3) Catálogo de vendors
                                           |                  clasifica y decodifica
                                           v
                                  Artefacto de sesión (run.json / run.db)
                                           |
                                (4) Motor de validación  -->  (5) Informes + exit code
```

| Módulo | Paquete | Qué hace |
| --- | --- | --- |
| Configuración | `trackaudit.config` | Modelos Pydantic de los 3 inputs, sustitución de `${env.X}`, export de JSON Schema. |
| (1) Navegación | `trackaudit.navigation` | Ejecuta acciones, maneja consent banner, diálogos, popups y SPA, y espera al identificador de página. |
| (2) Captura | `trackaudit.capture` | Init script que intercepta los data layers y sesión CDP que registra la red. Todo pasa por el `CaptureBus`, que etiqueta cada evento con su paso. |
| (3) Vendors | `trackaudit.vendors` | Firmas builtin (`builtin.yaml`) + custom, y decoders que convierten cada request en hits legibles. |
| (4) Validación | `trackaudit.validation` | Reglas de campo, referencias, orden, cardinalidad, ausencias, consentimiento. Trabaja solo sobre datos. |
| (5) Informes | `trackaudit.reporting`, `trackaudit.storage` | Consola (`rich`), HTML (Jinja2), JSON y SQLite. |

Principio clave: **se captura siempre y se valida según `checks`**. La validación trabaja sobre la sesión ya guardada, así que puedes revalidar una ejecución contra otra versión de la guía sin volver a navegar (`trackaudit validate`).

**Captura del data layer.** Antes de que se ejecute ningún script de la página, el init script define un setter sobre `window.dataLayer` (y cada data layer configurado). Cuando la página asigna el array, registra los elementos que ya traía (tipo `pre`) y envuelve `push`. Si GTM u otro contenedor sustituyen `push` por el suyo, la cadena se respeta y cada push se registra una sola vez. Cada registro guarda índice, timestamp, URL, el objeto pusheado y el **estado acumulado** del modelo con la semántica de GTM (los objetos se fusionan, los arrays se reemplazan). Los data layers de tipo objeto (`utag.data`, `digitalData`) se registran como snapshots cada vez que cambian, y en Tealium también en cada `utag.view/link`.

**Captura de red.** Se abre una sesión CDP por página (también en popups) con `Network.requestWillBeSent`, `responseReceived` y `loadingFailed`. Se guarda URL, método, `postData` (pidiéndolo con `Network.getRequestPostData` si no viene), headers relevantes, status, tipo (`Ping` para `sendBeacon`, `Image`, `XHR`, `Fetch`...) y fallos o bloqueos. Chromium se lanza con site isolation desactivado para que las requests de iframes de terceros pasen por la misma sesión.

## Input 1: definición del proceso

Un fichero YAML o JSON por proceso. Cada paso declara cómo se llega (`url_inicial` o `acciones`) y cómo se confirma la llegada (`identificador_pagina`, obligatorio). Ejemplo completo en [`examples/ecommerce_ga4_meta/proceso.yaml`](examples/ecommerce_ga4_meta/proceso.yaml).

| Campo | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `version` | int | `1` | Versión del esquema. |
| `nombre` | str | obligatorio | Nombre del proceso. |
| `navegador.headless` | bool | `true` | `--headed` en la CLI lo sobrescribe. |
| `navegador.viewport` | `{width, height}` | 1366×900 | |
| `navegador.dispositivo` | str | | Perfil de dispositivo de Playwright, ej. `"iPhone 14"`. |
| `navegador.user_agent`, `locale`, `timezone` | str | | |
| `navegador.headers_extra` | mapa | | Headers en todas las requests (ej. flag de QA). |
| `navegador.cookies_iniciales` | lista | | Cookies en formato Playwright (`name`, `value`, `domain` o `url`...). |
| `navegador.basic_auth` | `{usuario, password}` | | Para staging protegido. |
| `navegador.ejecutable` | str | | Ruta a Chromium. También `TRACKAUDIT_CHROMIUM_PATH`. |
| `navegador.bloquear_vendors` | bool | `false` | Responde 204 a los vendors clasificados (salvo tag managers y CMP) para no ensuciar datos reales. Las requests se capturan igual. |
| `timeouts.navegacion_ms`, `identificador_ms`, `accion_ms` | int | 30000, 15000, 10000 | Globales; cada paso puede sobrescribirlos en `pasos[].timeouts`. |
| `settle_ms` | int | `2000` | Espera tras cumplirse el identificador para recoger beacons tardíos (GA4 agrupa hits). |
| `data_layers[]` | lista | `[{nombre: dataLayer, tipo: gtm}]` | `tipo`: `gtm`, `adobe_cdl` (registra también `getState()`), `objeto`, `array_custom`. |
| `consentimiento.accion` | `aceptar`, `rechazar`, `ninguna` | `ninguna` | Click en el banner al empezar. |
| `consentimiento.selector_aceptar` / `selector_rechazar` | str | | Obligatorio según la acción. |
| `consentimiento.opcional` | bool | `true` | Si `false` y el banner no aparece, se anota en el paso. |
| `consentimiento.iframe`, `timeout_ms` | str, int | , 5000 | Banner dentro de un iframe; espera máxima. |
| `dialogos` | `aceptar`, `cancelar`, `fallar` | `aceptar` | Qué hacer con `alert/confirm/prompt`. |
| `pasos[].id` | slug | obligatorio | Clave que usan la guía y los checks. |
| `pasos[].nombre_paso` | str | obligatorio | |
| `pasos[].url_inicial` | str | solo paso 1 | Admite `${env.X}`. |
| `pasos[].acciones[]` | lista | pasos 2+ | Ver tabla de acciones. |
| `pasos[].identificador_pagina` | obj | obligatorio | Ver abajo. |
| `pasos[].spa` | bool | `false` | No espera al evento `load`; solo al identificador. |
| `pasos[].reintentos` | int | `0` | Reintenta las acciones si no se cumple el identificador. Ojo: puede duplicar eventos. |
| `pasos[].continuar_si_falla` | bool | `false` | Si `false`, un paso fallido marca los siguientes como `NO_EJECUTADO`. |
| `pasos[].settle_ms`, `pasos[].timeouts` | | | Overrides por paso. |

**Acciones**

| `tipo` | Parámetros | Notas |
| --- | --- | --- |
| `goto` | `url` | Navegación directa. |
| `click` | `selector`, `nth`, `iframe`, `abre_popup` | Con `abre_popup: true` el proceso continúa en la nueva pestaña (también capturada). |
| `rellenar` | `campos: {selector: valor}` | Valores con `${env.X}`, `${faker.email}`, `${faker.nombre}`, `${faker.telefono}`, `${faker.texto}`, `${faker.numero}`. |
| `seleccionar` | `selector`, `valor` | `<select>`. |
| `enviar` | `selector` | Si es un `<form>` usa `requestSubmit()` (dispara los handlers); si no, hace click. |
| `tecla` | `tecla`, `selector` | Ej. `Enter`. |
| `esperar` | `selector` y/o `ms` | Mejor apoyarse en el identificador. |
| `scroll` | `selector` o nada (hasta el final) | |
| `js` | `codigo` | Escape hatch. |

**Identificador de página**

```yaml
identificador_pagina:
  modo: todos                     # todos (AND, por defecto) | cualquiera (OR)
  url:
    regex: "/checkout/step-2$"    # sobre la URL completa
    # template: "/producto/{slug}"  alternativa: template de path (+ incluir_query: true)
  data_layer:
    fuente: dataLayer
    ambito: push                  # push: un push del paso cumple | estado: el estado acumulado cumple
    condicion: { event: pageView, page.name: "checkout:shipping" }   # valores o reglas
```

La herramienta sondea hasta que se cumple o vence `identificador_ms`. Si no se cumple, el paso queda en `ERROR_DE_NAVEGACION` con captura de pantalla. Funciona igual en SPA: los cambios de URL por History API y los pushes nuevos se evalúan en cada sondeo.

## Input 2: guía de expectativas

La guía describe qué debe pasar en cada página. Cada página se vincula a un paso con `paso: <id>` o con su propio `identificador_pagina`, que se evalúa contra lo capturado. Ejemplos completos en [`examples/ecommerce_ga4_meta/guia.yaml`](examples/ecommerce_ga4_meta/guia.yaml) y [`examples/leadgen_dl_identifier/guia.yaml`](examples/leadgen_dl_identifier/guia.yaml).

```yaml
version: 1
nombre: "Spec tracking v3.2"
todas_las_paginas:          # se aplica a todas las páginas
  esperado_eventos_analitica: [...]
paginas:
  - paso: confirmacion      # o identificador_pagina: {...}
    orden_importa: false
    campos_no_declarados: no_configurado   # no_configurado | ignorar | warning
    esperado_data_layer: [...]
    esperado_eventos_analitica: [...]
    esperado_pixeles_marketing: [...]
    esperado_otros: [...]
```

**Expectativa** (común a las cuatro listas)

| Campo | Descripción |
| --- | --- |
| `alias` | Nombre único en la guía para referenciar lo capturado: `${captura.<alias>.<ruta>}`. |
| `vendor`, `evento` | Obligatorio `vendor` en analítica y píxeles (`ga4`, `meta`, `google_ads`, `tiktok`, `linkedin`, `adobe_analytics`... ver `trackaudit vendors list`). `evento` también sirve en data layer como atajo de `match: {event: ...}`. |
| `match` | Condición para identificar el objeto entre todos los capturados del paso. |
| `regla` | `obligatorio` (por defecto), `opcional`, `prohibido`. |
| `cardinalidad` | `{min, max}`. `max: 1` detecta duplicados. |
| `campos` / `parametros` | Mapa ruta → regla de campo. |
| `severidad` | `error` (por defecto) o `warning`. |
| `tipo` | Solo `esperado_otros`: `cookie` (+ `nombre`, `valor`), `request` (+ `firma`), `pii` (+ `patron`). |
| `descripcion` | Texto para el informe. |

**Rutas de campo:** `page.name`, `ecommerce.items[0].item_id`, `items[-1].price`, `items[*].item_id` (lista de todos).

**Reglas de campo** (un valor escalar es atajo de `igual`)

| Regla | Ejemplo | Fallo |
| --- | --- | --- |
| `igual` | `currency: EUR` | ERROR. La comparación es tolerante: `"19.9"` = `19.9`. |
| `regex` | `{regex: "^G-[A-Z0-9]+$"}` | ERROR |
| `tipo` | `{tipo: number}`: `string`, `number`, `integer`, `boolean`, `array`, `object`, `null`, `numeric_string` | ERROR |
| `enum` | `{enum: [guest, logged_in]}` | ERROR |
| `rango` / `longitud` | `{rango: {min: 0.01}}`, `{longitud: {min: 1, max: 1}}` | ERROR |
| `contiene` / `no_vacio` | `{contiene: SKU-1}`, `{no_vacio: true}` | ERROR |
| `regla: obligatorio` | implícita | ausente = ERROR |
| `regla: opcional` | `{regla: opcional, tipo: string}` | ausente = WARNING |
| `regla: prohibido` | `{regla: prohibido}` | presente = ERROR |
| `coincide_con_url_parametro` | `{coincide_con_url_parametro: order}` | ERROR |
| `ref` | `{ref: "${captura.dl_purchase.ecommerce.value}"}` | ERROR (WARNING si la referencia no se resuelve) |
| `para_cada` | `items: {para_cada: {item_id: {regex: "^SKU"}}}` | ERROR por elemento |
| `severidad` | `{regla: opcional, severidad: warning}` | rebaja ERROR a WARNING |

**Referencias** disponibles en `ref` y en cualquier valor: `${url.actual}`, `${url.path}`, `${url.host}`, `${url.param.<n>}`, `${dl.<fuente>.<ruta>}` (estado del data layer en el momento del evento), `${captura.<alias>.<ruta>}` (de esta u otra página) y `${env.<VAR>}`. Se resuelven en una segunda pasada, así que el orden de declaración no importa.

**Cómo se leen los hits de cada vendor.** Los decoders normalizan cada request y las reglas se escriben sobre ese objeto (en el HTML ves todas sus claves):

| Vendor | Claves |
| --- | --- |
| GA4 (`/g/collect`, cualquier dominio, incluido sGTM) | `tid`, `cid`, `dl`, `dt`, `gcs`, `gcd`..., `en` (evento), `params.*` (sin `ep.`/`epn.`, números convertidos, `cu` → `params.currency`), `items[]` (`item_id`, `item_name`, `price`, `quantity`...), `user.*`. Un body con varios eventos genera un hit por evento. |
| Meta Pixel | `id`, `ev`, `eid`, `dl`, `cd.*` (`content_ids` como lista), `ud.*`. |
| Google Ads | `conversion_id`, `label`, `value`, `currency_code`, `oid`; evento `conversion` o `remarketing`. |
| LinkedIn | `pid`, `conversionId`; evento `conversion` o `pageview`. |
| TikTok, Snap, Adobe Edge, GA4 MP | JSON del body tal cual. |
| Adobe Analytics | Query (`pageName`, `events`, `v1`...), `rsid`, `events_lista`; evento `pageview` o `link`. |

**Veredictos**

| Estado | Significado |
| --- | --- |
| `OK` | Cumple. |
| `WARNING` | Presente con desviación (opcional ausente, severidad warning, referencia no resuelta). |
| `ERROR` | Esperado y ausente, valor incorrecto, prohibido presente, duplicado u orden incorrecto. |
| `NO_CONFIGURADO` | Capturado sin regla en la guía (push, hit o campos sin declarar). Informativo salvo `checks.no_configurado: warning`. |
| `NO_VALIDADO` | El módulo está desactivado: se capturó pero no se validó. |
| `ERROR_DE_NAVEGACION` / `NO_EJECUTADO` | El identificador del paso no se cumplió / paso posterior a un fallo. |

## Input 3: configuración de ejecución y checks

`run.yaml` une proceso, guía, módulos activos, vendors custom y salidas. Ejemplo en [`examples/ecommerce_ga4_meta/run.yaml`](examples/ecommerce_ga4_meta/run.yaml).

| Campo | Descripción |
| --- | --- |
| `proceso`, `guia` | Rutas relativas al propio `run.yaml`. |
| `entorno` | Variables para `${env.X}`. Precedencia: entorno real > `entorno` > `--env-file`. |
| `checks.<modulo>` | `data_layer`, `analytics_events`, `marketing_pixels`, `consent` (desactivado por defecto), `otros`. Forma corta `true/false` o `{activo, severidad_minima, vendors}`. |
| `checks.consent` | `modo`: `antes_de_consentir` (ningún píxel de marketing antes del click en el banner), `estado_por_evento` (ningún píxel con `ad_storage=denied` según los `gtag('consent', ...)` del data layer) o `ambos`. `vendors_permitidos_sin_consentimiento`. |
| `checks.por_paso.<paso>` | Override de cualquier módulo para un paso. |
| `checks.no_configurado` | `informar` (por defecto) o `warning`. |
| `vendors_custom[]` | Firmas adicionales (ver siguiente sección). |
| `captura.ignorar_dominios` | Regex de hosts que no se guardan (CDNs, fuentes). |
| `captura.screenshot` | `nunca`, `por_paso` (por defecto), `solo_errores`. |
| `salidas` | `dir` (admite `${fecha}` y `${proceso}`), `html`, `json`, `sqlite`, `consola: resumen|detalle`, `fail_on: error|warning`. |

Precedencia de los checks: flags de CLI > `por_paso` > `checks` > valores por defecto. Un módulo desactivado sigue capturando: sus datos salen en el informe y sus expectativas como `NO_VALIDADO`.

Para autocompletado en el editor, exporta los JSON Schema: `trackaudit schema export ./schemas`.

## Añadir un vendor custom al catálogo

Añade la firma en `vendors_custom` del `run.yaml`. Las custom se evalúan antes que las builtin, y una custom con el mismo `id` que una builtin la reemplaza.

```yaml
vendors_custom:
  - id: sgtm_meta_capi
    nombre: "sGTM → Meta CAPI"
    categoria: server_side        # analitica | marketing | cmp | server_side | tag_manager | otro
    match:
      dominio: "^sgtm\\.midominio\\.com$"   # regex sobre el host
      path: "^/capi"                         # regex sobre el path
      metodo: POST
      parametros: { v: "^2$" }               # regex sobre parámetros de query o body form
    decoder: json                 # query | form | json | ga4 | meta | adobe | google_ads | floodlight | linkedin
    evento_desde: event_name      # ruta del nombre de evento en el objeto decodificado (admite events.0.name)
```

- La `categoria` decide qué módulo lo valida: `analitica` → `analytics_events`, `marketing` → `marketing_pixels`. Cualquier categoría se puede comprobar desde `esperado_otros` con `tipo: request` y `firma: <id>`.
- Para un formato propietario, escribe un decoder en Python y referencia `decoder: "python:mi_paquete.decoders:mi_decoder"`. Firma: `(url, metodo, post_data, evento_desde) -> list[(evento, dict)]`.
- Para añadirlo al catálogo builtin de forma permanente, edítalo en `src/trackaudit/vendors/builtin.yaml`.
- `trackaudit vendors list --config run.yaml` muestra el catálogo efectivo.

## CLI, salidas y exit codes

```bash
trackaudit run run.yaml [--headed] [--disable marketing_pixels] [--enable consent] \
                        [--step confirmacion:otros=off] [--fail-on warning] \
                        [--set BASE_URL=https://staging...] [--env-file .env] [--out reports/x]
trackaudit run --process proceso.yaml --spec guia.yaml
trackaudit validate reports/x/run.json --spec guia_v4.yaml [--config run.yaml]   # sin navegar
trackaudit vendors list [--config run.yaml]
trackaudit schema export ./schemas
```

| Exit code | Cuándo |
| --- | --- |
| 0 | Sin errores (puede haber WARNING; con `--fail-on warning`, no). |
| 1 | Algún `ERROR` (o `WARNING` con `--fail-on warning`). |
| 2 | Algún `ERROR_DE_NAVEGACION` o paso `NO_EJECUTADO`. |
| 3 | Configuración inválida. |

Salidas por ejecución:

- **Consola:** resumen por paso con conteo por estado y detalle de errores (`salidas.consola: detalle` añade los warnings).
- **`report.html`:** autocontenido. Por paso: identificador verificado, captura de pantalla, veredictos filtrables con esperado vs. capturado y enlace a la evidencia, tabla del data layer con payload y estado acumulado, requests por vendor con la request cruda y el payload decodificado en clave-valor, y cookies.
- **`run.json`:** sesión completa + veredictos + resumen.
- **`run.db`:** SQLite con tablas `runs`, `pasos`, `data_layer`, `requests`, `hits`, `veredictos`, acumulando ejecuciones si reutilizas el fichero.

## Integración en CI

[`examples/github-actions/tracking-audit.yml`](examples/github-actions/tracking-audit.yml) es una plantilla para copiar en `.github/workflows/` del repositorio de la web: ejecuta la auditoría contra staging en cada PR, sube el informe como artefacto y falla el job si hay errores. [`.github/workflows/ci.yml`](.github/workflows/ci.yml) ejecuta los tests de esta herramienta.

## Límites conocidos

- Solo Chromium: la captura de red depende de CDP.
- Las requests que lanza un service worker no pasan por la sesión CDP de la página y no se capturan.
- Si un contenedor hace un `dataLayer.push` desde dentro de su propio `push`, ese push anidado no se registra por separado.
- Un beacon que una página envía al descargarse (por ejemplo el último lote de GA4) se asigna al paso siguiente. Sube `settle_ms` si ves hits en el paso equivocado.
- `reintentos` repite las acciones del paso, lo que puede duplicar eventos (y disparar errores de cardinalidad).
