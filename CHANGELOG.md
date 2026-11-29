# Changelog

All notable changes to this project will be documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and this project uses semantic versioning principles.

## [0.2.0] - Unreleased

Esta versión cambia el nombre del paquete del engine, de varios módulos y de
las clases de transmisión, sin alias de compatibilidad. Antes de actualizar,
revisar la guía de migración de esta sección.

### Breaking changes

- El engine se importa como `kilasifen.engine`. El paquete `pysifen` dejó de
  existir y la distribución ya no lo incluye.
- Se eliminó `kilasifen.engine.CommonMixin`. Las clases generadas desde los
  XSD heredan ahora de `kilasifen.engine.binding.BindingMixin`, que ofrece los
  mismos métodos: `from_xml`, `from_path`, `to_xml`, `validate_xml` y
  `sign_xml`. Cambian dos nombres de parámetro: `from_xml` recibe `xml` (antes
  `xml_string`) y `from_path` recibe `path` (antes `file_path`).
- Se eliminó el módulo `kilasifen.engine.assinatura`. La firma está en
  `kilasifen.engine.firma.sign_xml` y se sigue exportando como
  `kilasifen.engine.sign_xml`.
- El paquete `kilasifen.engine.transmissao` fue reemplazado por
  `kilasifen.engine.transmision`. `TransmissaoBase`, `TransmissaoDE` y
  `TransmissaoEvento` pasan a ser `TransmisionBase`, `TransmisionDE` y
  `TransmisionEvento`; `ConsultaSIFEN` conserva su nombre. No quedan alias con
  los nombres anteriores, tampoco en la fachada `kilasifen.engine`.
- El segundo parámetro de `get_endpoint` se llama `servicio` (antes
  `servico`). Solo afecta a las llamadas que lo pasan por nombre.
- El extra de instalación `transmissao` ahora se llama `transmision`.
- Los adaptadores de la plataforma en `kilasifen.infrastructure.sifen`
  reemplazan el prefijo `Pysifen` por `KilaSifen`: `KilaSifenEmissionEngine`,
  `KilaSifenDocumentTransport`, `KilaSifenEventGateway`,
  `KilaSifenQueryGateway`, `KilaSifenPayloadMapper` y `KilaSifenEmissionInput`.
- Los bindings se generan con `scripts/generate_bindings.py` (xsdata 26.2, con
  la configuración dentro del script y un modo `--check` que detecta deriva
  sin escribir). Se eliminaron `script.sh` y `.xsdata.xml`.
- Muestras de `kilasifen/engine/de/samples/v150/`: ya no se distribuyen
  `factura_exportacion.xml`, `factura_importacion.xml` ni
  `comprobante_retencion.xml`, porque `DE_Types_v150.xsd` no admite los tipos
  2, 3 y 8 (el patrón es `1|[4-7]|9|10` y sus descripciones están comentadas).
  Las cinco restantes (`factura_electronica`, `autofactura`,
  `nota_credito`, `nota_debito` y `nota_remision`, tipos 1, 4, 5, 6 y 7) se
  rehicieron con datos ficticios nuevos, así que cambian CDC, RUC, nombres,
  ítems y totales.
- Los mensajes de error de `kilasifen.engine.transmision`,
  `kilasifen.engine.firma` y del firmador PKCS12
  (`kilasifen.engine.sdk.signer`) ahora están en español. El código que compare
  el texto de esos mensajes tiene que ajustarse. Eso incluye
  `SifenUnexpectedResponseError` (definida en `kilasifen.engine.sdk.errors`):
  su mensaje pasa de `Unexpected SIFEN response: expected X, received Y` a
  `Respuesta inesperada del SIFEN: se esperaba X y se recibio Y`.
- Los extras `sign` y `transmision` exigen `signxml>=5.1` (antes `>=3.0`).
- Plataforma: `DocumentEmissionEngine.emit_document` se reemplaza por dos
  pasos, `prepare_document` (arma, firma y envuelve el `rEnviDe` sin tocar la
  red) y `submit_prepared(request_xml=...)` (envía ese texto sin cambios).
  `DocumentSubmissionTransport.submit` recibe `request_xml` en lugar de
  `signed_xml`. Se eliminan `EmissionOutcome` y
  `EmissionTransportUncertainError`; aparece `PreparedSubmission`. Solo afecta
  a quien implemente motores o transportes propios para los workers. Además,
  `prepare_document` rechaza con `SifenValidationError` un payload con XML ya
  firmado del que no se puede obtener el `Id` del DE (el CDC): el documento
  queda `failed` y no se envía nada. Antes ese XML se enviaba con el CDC
  vacío, y una respuesta perdida ya no se podía reconciliar.
- Plataforma: `EventSubmissionGateway.submit_event` se reemplaza por
  `prepare_event` y `submit_prepared(request_xml=...)`; aparece
  `PreparedEventSubmission` y `EventSubmissionOutcome` deja de llevar
  `generated_xml`, `signed_xml` y `request_xml`.
  `EventService.process_queued_event` se reemplaza por
  `begin_queued_event_attempt` y `record_event_attempt`, que el worker llama
  en transacciones separadas.
- API de webhooks: `POST /v1/emitters/{emitter_id}/webhooks/{endpoint_id}/deliveries/replay`
  recibe sólo `{"delivery_id": "..."}` y reenvía una entrega que la plataforma
  ya generó para el mismo emisor (mismo `type`, `data` y `occurred_at`, con
  `delivery_id` nuevo). Los campos `event_type` y `payload` se rechazan con
  `422`. Para probar un endpoint existe
  `POST /v1/emitters/{emitter_id}/webhooks/{endpoint_id}/test`, que envía el
  evento sintético `webhook.test`. En el SDK TypeScript, `WebhookReplayInput`
  pasa a ser `{ delivery_id }` y se agrega `webhooks.sendTestEvent`. Es un
  cambio de semántica dentro de `/v1` justificado por seguridad (ver la
  sección Security).
- Engine, lotes (decisiones F65 y F66; ver Fixed): `poll_lote_status` devuelve
  un `LoteResult` en lugar de la respuesta cruda y ya no acepta
  `pending_codes`. `PollingConfig` suma `initial_delay_seconds` y cambia sus
  valores por defecto a 600 s antes de la primera consulta, 600 s entre
  consultas, 48 h de espera y ningún tope de intentos (antes 2 s, 120 s y 60
  intentos). `SifenClient.enviar_lote_y_esperar` devuelve ese `LoteResult`,
  lanza `SifenRejectionError` si la recepción no fue `0300` y `SifenLoteError`
  si falta `dProtConsLote`. `enviar_lote` rechaza con `ValueError`, sin
  enviar, un lote que mezcle `iTiDE` o RUC emisores, repita un CDC, tenga un
  `rDE` sin `DE/@Id`, `iTiDE` o `dRucEm`, traiga blancos entre etiquetas o
  supere 1000 KB.
- Engine, consulta DTE: `poll_dte_async_status` ya no trae textos de
  "pendiente" por defecto (eran inventados); sin `pending_tokens` devuelve la
  primera respuesta. También espera `initial_delay_seconds` antes de la
  primera consulta.
- Plataforma, respuestas del SIFEN y reenvíos (decisiones fiscales F60-F64,
  con citas en `docs/normativa/matriz.md`):
  - La respuesta de siRecepDE se clasifica por `dEstRes` normalizado; un
    «Aprobado con observación» queda `approved_with_observation` y ya no
    `rejected`, y una respuesta sin `dEstRes` y sin `0260` queda
    `retry_pending` (`sifen_unclassified`) en lugar de `rejected`.
  - Política de reenvío: un documento cuyo CDC responde `0420` en la consulta
    vuelve a `queued` y se reenvía el mismo DE firmado; antes nunca se
    reenviaba. Un rechazo `1001`/`1002` se confirma por CDC antes de quedar
    firme y uno `0161`/`0162` se reenvía (`retryable_server_error`).
  - Todo reenvío viaja en un `rEnviDe` nuevo con `dId` nuevo alrededor del
    mismo `rDE` firmado; también el de un request que no salió, que antes
    viajaba idéntico. `DocumentEmissionEngine` suma el método
    `wrap_signed_document(signed_xml=...)`: quien implemente un motor propio
    tiene que agregarlo.
  - La reconciliación ya no reemplaza `signed_xml` por el `xContenDE` de la
    consulta.
  - `DocumentQueryOutcome.status` y el `status` de
    `GET/POST .../queries/documents/{id}` valen `found` (`0422`),
    `not_found_or_not_approved` (`0420`) o `error`; antes cualquier código sin
    contenido era `not_found`.
  - Un evento solo queda `approved` con `0600`; `0260` y `0300` pasan a ser
    rechazos.
- Plataforma, cancelación e inutilización (F70-F72):
  - El plazo de cancelación se cuenta desde `sifen_approved_at` (o una cota
    inferior) y no desde `updated_at`. Una segunda cancelación con otra
    pendiente responde `409 events.cancel.already_pending`. Los documentos
    asociados rechazados, fallidos o en cola ya no bloquean la cancelación,
    salvo que tengan su DE firmado con CDC y un job activo que los va a
    enviar (reenvío tras `0420`, rechazo `0161`/`0162` por reenviar).
  - Inutilizar números con documento `rejected`, `failed` o `queued` abortado
    ahora está permitido y esos documentos pasan al estado nuevo
    `inutilized`. Ya no existe el tope de 45 días ni el error
    `events.inutilize.deadline_exceeded`. El timbrado tiene que ser del
    emisor (`422 events.inutilize.unknown_timbrado`).
  - `EventService` deja de recibir `numbering_repository` y recibe
    `stamping_repository` (obligatorio para inutilizar) y `query_gateway`;
    `inutilize_numbers` devuelve también la lista de avisos.
  - `process_event_job` consulta el CDC con un `query_gateway` (por defecto el
    real) antes de reenviar una cancelación incierta.
- Plataforma: el timbrado se elige con la fecha de `dFeEmiDE` y no con la del
  servidor; sin un timbrado activo en esa fecha el documento queda `failed`
  (validación local) en lugar de abortar el job con `RuntimeError`.
- Webhooks de documentos: las transiciones a `approved_with_observation`,
  `cancelled` e `inutilized` se publican como
  `document.approved_with_observation`, `document.cancelled` y
  `document.inutilized`, y ya no como `document.updated`. Un endpoint
  suscrito solo a `document.updated` deja de recibirlas: hay que sumar esos
  tipos a `event_subscriptions` (o dejarlo suscrito a todos).
- Correcciones fiscales del emisor, el receptor y las fechas (cambios de
  semántica dentro de `/v1` justificados por la normativa vigente; fuentes en
  `docs/normativa/matriz.md`):
  - Un emisor necesita un **perfil fiscal** (`fiscal_profile`: tipo de
    contribuyente, 1 a 9 actividades económicas, domicilio con departamento,
    ciudad, teléfono y email, overrides por establecimiento) para crear
    documentos tipados: sin él la creación responde
    `422 emitters.fiscal_profile_required`. Los emisores existentes migran
    con el perfil vacío. `gEmis` y el CDC salen sólo del emisor y su perfil.
  - `POST/PATCH /v1/emitters` validan la identidad: RUC de 3-8 caracteres con
    el patrón `tRuc`, `dv` igual al módulo 11, `legal_name` de 4-255, CSC de
    32 alfanuméricos e IdCSC de 1-9999 (se guarda con 4 dígitos).
  - En los documentos, `emisor.ruc`, `emisor.dv`, `emisor.razon_social` y
    `tipo_contribuyente` sólo se aceptan si coinciden con el emisor
    (`422 documents.emisor.identity_mismatch`); los campos de dirección,
    contacto y actividad de `emisor` quedan obsoletos y se ignoran.
  - `cliente`: con RUC son obligatorios `tipo_contribuyente` y un DV válido
    (como `RUC-DV` o `dv`); un no contribuyente sólo puede ser B2C o B2F y
    siempre informa su documento (también en B2F); el innominado sólo vale
    en facturas B2C, se escribe con `0` y `Sin Nombre` y se rechaza desde
    7.000.000 Gs; la dirección es obligatoria en B2F y opcional en B2C, y con
    dirección fuera de B2F se exigen `departamento`, `ciudad` y
    `descripcion_ciudad`; `pais_descripcion` se toma del XSD;
    `compras_publicas` pasa a ser opcional en B2G.
  - `responsable_generacion.tipo_documento` es obligatorio y admite 1-4 o 9
    (este último con `descripcion_tipo_documento`); `cargo` de 4-100.
  - `codigo_seguridad` ya no toma la constante `123456789`: si se omite se
    genera uno aleatorio al crear el documento; `0` o un valor igual al
    número asignado responden `422`.
  - `fecha_emision` fuera de la ventana del SIFEN (más de 720 h atrás, más de
    120 h adelante o antes del 2018-11-22) responde `422`; una fecha a más de
    120 h de la transmisión crea el documento con un aviso en el nuevo campo
    `fiscal_warnings`.
  - `dFecFirma` pasa a ser la hora real de la firma y no la fecha de emisión.
- Correcciones fiscales de montos, IVA, redondeo, pagos y monedas (MT v150
  con las NT 01, 08, 10 y 13; detalle y fuentes en
  `docs/normativa/matriz.md`). Un único calculador
  (`kilasifen.domain.documents.totals`) sirve a la API y al XML:
  - **El redondeo deja de aplicarse por defecto.** El nuevo campo
    `redondeo` vale `ninguno` (dRedon 0) o `multiplo_50`, que lleva
    `dTotOpe` hacia abajo a un múltiplo de 50 Gs y sólo se admite en PYG
    (`422 documents.redondeo.only_pyg`; con un total menor a 50 Gs,
    `documents.redondeo.total_below_50`). Antes se redondeaba siempre, y las
    monedas extranjeras a 0,50.
  - **Descuento global por porcentaje.** El nuevo campo
    `porcentaje_descuento_global` es `dPorcDescTotal` y se aplica a cada
    ítem como `dDescGloItem = porcentaje * precio_unitario / 100` (NT 01).
    `items[].descuento_global` pasa a ser opcional y, si se envía, tiene que
    coincidir con ese cálculo con una variación de 0,8
    (`422 documents.items.descuento_global_mismatch`). Antes `dPorcDescTotal`
    mezclaba los descuentos particulares.
  - `proporcion_gravada` es obligatoria y está entre 0 y 100 (sin
    incluirlos) en `gravado_parcial`; ya no tiene default 100. Un ítem
    exento o exonerado se escribe con `dPropIVA` 0 y `dBasExe` 0, y el
    gravado parcial con las fórmulas de la NT 13.
  - El IVA por ítem (`dBasGravIVA`, `dLiqIVAItem`, `dBasExe`) y sus totales
    llevan decimales en lugar de redondearse a guaraníes enteros campo por
    campo: 2 en PYG y hasta 8 en otras monedas. En un gravado parcial
    `dBasExe` es el resto del ítem, y los totales son la suma exacta de lo
    que llevan los ítems. Los subtotales se informan con 0 cuando algún ítem
    los necesita.
  - Pagos: `formas_pago[].moneda` y `cuotas[].moneda` toman por defecto la
    moneda de la operación (antes PYG); `dTiCamTiPag` se informa si y sólo si
    el pago no es en PYG (con el `tipo_cambio` de la operación como default
    si el pago va en esa moneda); un pago en PYG con `tipo_cambio` responde
    `422`. En contado los pagos tienen que sumar `dTotGralOpe` (tolerancia
    0,50). Un crédito con `monto_entrega_inicial` exige `formas_pago` con los
    pagos de esa entrega, que tienen que sumarla; sin entrega inicial no se
    admiten `formas_pago`.
  - Las descripciones de moneda (`dDesMoneOpe`, `dDMoneTiPag`, `dDMoneCuo`)
    son el nombre ISO oficial del XSD (`Guarani`, `US Dollar`); `moneda`
    tiene que ser un código de `Monedas_v150.xsd` cuyo nombre quepa en 20
    caracteres, y `formas_pago[].moneda_descripcion` queda obsoleto y se
    ignora.
  - `tipo_impuesto` 2 (ISC) se rechaza: el contrato tipado no lo puede
    expresar (1902).
  - Montos con más decimales que el XSD (8; 4 en pagos y tipos de cambio)
    responden `422`.
- Código QR y KuDE (MT v150 §13.3, §13.4 y §13.8; NT 08, 10 y 23; Decreto
  872/2023; detalle y fuentes en `docs/normativa/matriz.md`):
  - **Una sola implementación del QR**, con los valores literales del XML
    firmado: `kilasifen.engine.sdk.fiscal`. `build_qr_payload` deja de
    formatear los montos con 8 decimales (`300000.00000000`): usa el texto
    del campo (un `int` o un `Decimal` que se imprima igual) y `0` si falta,
    y reproduce el ejemplo oficial del MT (hash `97ddbb3c…74ed`). Rechaza
    con `ValueError` un `float`, una fecha D002 sin hora, un D206 con DV o
    fuera del patrón `tRuc` y un D210 fuera de `tdNumDocId`. Sin
    `d_ruc_rec` ni `d_num_id_rec` lanza `ValueError` (antes escribía
    `dRucRec=0`): el receptor no se supone, porque un QR que no coincide con
    el XML se rechaza (2500).
  - `build_qr_payload_from_signed_xml` toma `nVersion` de `dVerFor`
    (`qr_version` pasa a ser opcional y, si se envía, tiene que coincidir),
    el `DigestValue` de `rDE/Signature` y escribe `dTotIVA=0` cuando el DE
    no trae F017 (antes la autofactura lanzaba `ValueError`).
  - Ninguna de las dos devuelve más `hash_input`, que contenía el CSC.
  - Se elimina `kilasifen.infrastructure.kude.qr_generator.build_sifen_qr_url`:
    la plataforma calcula el `dCarQR` con el engine. Con un receptor no
    contribuyente el QR pasa a llevar `dNumIDRec` (antes `dRucRec`), un
    `IdCSC` guardado como `1` se escribe `0001` y un CSC que no tenga 32
    alfanuméricos deja el documento `failed` por validación local
    (`documents.qr.invalid`).
  - `GET .../kude` y `.../kude/data` responden
    `409 documents.kude_not_available` (con `details.internal_status`) para
    documentos `rejected`, `failed`, `inutilized`, `cancelled` o en un estado
    desconocido; siguen disponibles para `approved*` y para los que van en
    camino al SIFEN.
  - En `/kude/data`, `totales.total_general_guaranies` pasa a ser
    `dTotalGs` (F023) cuando la moneda no es PYG (antes era `dTotGralOpe`);
    el nuevo `totales.total_general_operacion` es `dTotGralOpe`.
- Plataforma: `KilaSifenPayloadMapper.map_document` y
  `build_typed_document_xml` aceptan `signed_at` (y el builder
  `test_emitter_name_literal`); `KilaSifenEmissionEngine` acepta `clock`.
  `Emitter`, `EmitterSummary` y `Document` suman campos con valor por
  defecto (`fiscal_profile`, `security_code`, `fiscal_warnings`) y
  `EmitterRepository` suma `get_summary`.
- SDK TypeScript: `idempotencyKey` es obligatoria en `facturas.create`,
  `notasCredito.create` y `notasDebito.create` (el tercer argumento deja de
  ser opcional). Una creación sin clave no se puede reintentar sin riesgo: si
  la respuesta se pierde, el error llega como reintentable y un segundo
  `create` sin clave ni `external_id` hace que la API numere y envíe al SIFEN
  otra factura por la misma venta. TypeScript lo rechaza al compilar; en
  JavaScript, una clave ausente, en blanco o de más de 128 caracteres lanza
  `TypeError` antes de enviar el pedido. La API HTTP no cambia:
  `idempotency_key` sigue siendo opcional allí.
- El sandbox sigue al emisor, no al runtime (ADR-0006): `X-Kila-Test-Outcome`
  se acepta para un emisor con `tax_environment: test` en cualquier
  instalación y, para uno de producción, responde
  `422 sandbox.test_emitter_required` (`details.required_tax_environment`),
  que reemplaza a `sandbox.test_runtime_required`. `SandboxOutcomePolicy` ya no
  recibe argumentos y `apply`/`resolve` piden `tax_environment`;
  `DeterministicSandboxTransport` y `DeterministicSandboxQueryGateway` reciben
  `tax_environment` en lugar de `runtime_environment`.
- `details.allowed` de `emitters.tax_environment_mismatch` es una lista con los
  ambientes que permite la instalación (antes, un texto).
- Los gateways y servicios rechazan un ambiente desconocido, no permitido o mal
  ruteado con `TaxEnvironmentError`
  (`kilasifen.domain.emitters.environments`), antes `SifenValidationError`.

### Guía de migración

La columna "Antes" usa los nombres bajo `kilasifen.engine`. Si el código
todavía importa `pysifen`, aplicar primero la primera fila y después el resto.

| Antes | Ahora |
| --- | --- |
| `import pysifen`, `from pysifen.<módulo> import ...` | `import kilasifen.engine`, `from kilasifen.engine.<módulo> import ...` |
| `kilasifen.engine.CommonMixin` | `kilasifen.engine.binding.BindingMixin` |
| `from_xml(xml_string=...)`, `from_path(file_path=...)` | `from_xml(xml=...)`, `from_path(path=...)` |
| `from kilasifen.engine.assinatura import sign_xml` | `from kilasifen.engine.firma import sign_xml` o `from kilasifen.engine import sign_xml` |
| `kilasifen.engine.transmissao` | `kilasifen.engine.transmision` |
| `TransmissaoBase` | `TransmisionBase` (en `kilasifen.engine.transmision.base`) |
| `TransmissaoDE` | `TransmisionDE` |
| `TransmissaoEvento` | `TransmisionEvento` |
| `get_endpoint(ambiente, servico=...)` | `get_endpoint(ambiente, servicio=...)` |
| `pip install "kilasifen[transmissao]"` | `pip install "kilasifen[transmision]"` |
| `Pysifen<Nombre>` en `kilasifen.infrastructure.sifen.{engine,event,mapper,query}` | `KilaSifen<Nombre>` en el mismo módulo (por ejemplo, `PysifenEmissionEngine` pasa a `KilaSifenEmissionEngine`) |
| `./script.sh` junto con `.xsdata.xml` | `python scripts/generate_bindings.py` (agregar `--check` para solo verificar) |
| `factura_exportacion.xml`, `factura_importacion.xml`, `comprobante_retencion.xml` | Sin reemplazo |
| Valores fijos copiados de las muestras anteriores (CDC, RUC, totales) | Leerlos de las muestras nuevas; los tests del repositorio los declaran en `tests/_muestras.py` |
| Comparar el texto de un mensaje de error del engine | Comparar por tipo de excepción; los textos cambiaron |
| `signxml>=3.0` | `signxml>=5.1` |
| `POST .../deliveries/replay` con `{"event_type", "payload"}` (o `webhooks.replay(..., { event_type, payload })` en el SDK) | `POST .../webhooks/{endpoint_id}/test` (`webhooks.sendTestEvent`) para probar el endpoint; `{"delivery_id": "..."}` para reenviar una entrega existente |
| `poll_lote_status(...)` devolvía la respuesta de la consulta de lote | Leer `resultado.response` (última respuesta) y `resultado.documents` (un `LoteDocumentResult` por CDC); pasar `cdcs` y `consultar_de` para el paso a siConsDE tras `0364` o 48 h |
| `poll_lote_status(..., pending_codes=(...))` | Sin reemplazo: el único código pendiente es `0361` |
| `PollingConfig()` con 2 s, 120 s y 60 intentos | `PollingConfig()` con 600 s, 48 h y sin tope; en pruebas, `PollingConfig(initial_delay_seconds=0, interval_seconds=0)` o `clock`/`sleep` simulados |
| `poll_dte_async_status(...)` con `PENDIENTE`, `EN PROCESO` y `PROCESANDO` por defecto | Pasar `pending_tokens=(...)` explícitos; el servicio es experimental |
| Emisor sin datos fiscales; dirección, teléfono, email y actividad enviados en `factura.emisor` | Cargar una vez `fiscal_profile` con `PATCH /v1/emitters/{emitter_id}` con los datos del RUC (Marangatu); dejar de enviarlos en cada documento |
| `cliente` con RUC sin `tipo_contribuyente` (se asumía 2) ni DV | Enviar `tipo_contribuyente` y el RUC como `RUC-DV` (o `dv`) |
| Consumidor innominado con `nombre` y dirección inventados | `{"naturaleza": 2, "tipo_operacion": 2, "tipo_documento_identidad": 5}`; nombre y número los pone la plataforma |
| `codigo_seguridad` fijo en cada documento | Omitirlo (la plataforma genera uno aleatorio) o enviar un valor aleatorio distinto por documento |
| `responsable_generacion` sin `tipo_documento` (se asumía 1) | Enviar `tipo_documento` (1-4 o 9 con `descripcion_tipo_documento`) |
| Total redondeado automáticamente a múltiplos de 50 Gs | Enviar `"redondeo": "multiplo_50"` cuando corresponda (sólo PYG); por defecto ya no se redondea |
| `items[].descuento_global` como monto libre por ítem | Enviar `porcentaje_descuento_global` en el documento; la plataforma calcula `dDescGloItem` |
| `gravado_parcial` sin `proporcion_gravada` (se asumía 100) | Enviar `proporcion_gravada` entre 0 y 100 (sin incluirlos) |
| Crédito con `monto_entrega_inicial` sin pagos | Enviar `formas_pago` en `condicion_operacion` con los pagos de esa entrega |
| `formas_pago[].moneda` omitida en una operación en otra moneda (se asumía PYG) | Omitida vale la moneda de la operación; enviar `moneda` y `tipo_cambio` si el pago es en otra |
| `formas_pago[].moneda_descripcion` | Sin efecto: se escribe el nombre oficial de la moneda |
| `build_qr_payload(..., d_tot_gral_ope=300000.0)` o una fecha `AAAA-MM-DD` | Pasar el texto de F014/F017 y de D002 (`AAAA-MM-DDThh:mm:ss`) del XML firmado, o directamente `build_qr_payload_from_signed_xml` |
| `build_qr_payload(...)` / `generate_dcarqr(...)` sin receptor | `d_ruc_rec=<D206>` si `iNatRec` es 1; `d_num_id_rec=<D210>` si es 2, o `"0"` para el innominado o un DE sin D210 |
| `payload["hash_input"]` de `build_qr_payload*` | Sin reemplazo: el CSC no se devuelve; usar `step1` y `c_hash_qr` |
| `qr_generator.build_sifen_qr_url(...)` | `kilasifen.engine.sdk.fiscal.build_qr_payload_from_signed_xml(signed_xml=..., id_csc=..., csc=..., environment=...)["url"]` |
| `/kude/data` → `totales.total_general_guaranies` como total de la operación | `totales.total_general_operacion` (F014); `total_general_guaranies` es F023 fuera de PYG |
| Descargar el KuDE de un documento rechazado, fallido o cancelado | Sin reemplazo: responde `409 documents.kude_not_available`. Un DE rechazado o fallido se corrige y se reenvía, o se inutiliza su número; un DTE cancelado no tiene un KuDE válido que entregar |
| Documentos firmados por una versión anterior que siguen en `retry_pending` o `reconciliation_required` | Se reenvían tal cual, con el `dCarQR` de esa versión (por ejemplo `dRucRec` con el D210 de un no contribuyente), que el SIFEN puede rechazar con 2500. Dejar que terminen antes de actualizar; si alguno se rechaza, tratarlo como cualquier rechazo (MT v150 §6.5; Decreto 872/2023 Art. 29) |
| `kila.facturas.create(emitterId, input)` (y las notas) sin opciones en el SDK TypeScript | `kila.facturas.create(emitterId, input, { idempotencyKey })`, con una clave estable guardada con la venta |
| Un KuDE propio armado con `/kude/data` que redondea los montos | Imprimir el literal completo de cada monto (MT v150 §13.2 y §6.6), cambiando sólo los separadores |
| Comparar el código `sandbox.test_runtime_required` | `sandbox.test_emitter_required`; el sandbox depende del `tax_environment` del emisor, no de `KILA_SIFEN_ENVIRONMENT` |
| `SandboxOutcomePolicy(runtime).apply(snapshot, outcome)` / `.resolve(snapshot)` | `SandboxOutcomePolicy().apply(snapshot, outcome, tax_environment=...)` / `.resolve(snapshot, tax_environment=...)` |
| `DeterministicSandboxTransport(runtime_environment=..., outcome=...)` (y el gateway de consulta) | `DeterministicSandboxTransport(tax_environment=<emisor>, outcome=...)` |
| `details.allowed == "test"` en `emitters.tax_environment_mismatch` | `details.allowed == ["test"]` (o `["production", "test"]`) |
| `except SifenValidationError` alrededor de un gateway para detectar otro ambiente | `except TaxEnvironmentError`, con `code` y `details` |

### Added

- Un ambiente SIFEN por emisor en la misma instalación (ADR-0006).
  `KILA_SIFEN_SIFEN_ENVIRONMENT` dice hasta dónde llega la instalación: `test`
  acepta sólo emisores de prueba, como antes; `production` acepta emisores de
  prueba y de producción. Toda llamada al SIFEN (recepción, consulta de DE y de
  RUC, eventos) toma el servidor del `tax_environment` del emisor por un único
  mapeo explícito (`infrastructure/sifen/routing.py`) y comprueba que la
  dirección sea la del servidor oficial de ese ambiente antes de conectarse. Un
  ambiente desconocido, no permitido o mal ruteado no envía nada; en los
  workers es una falla final `environment_refused`, nunca un reenvío.
- Los webhooks de documentos (`document.*`) y de eventos (`document.cancelled`,
  `document.nominated`, `numbering.inutilized`) traen `sifen_environment` en
  `data`, para distinguir documentos de prueba y de producción sin otra
  llamada. El cambio es aditivo.
- Lo que la instalación no alcanza se rechaza al crearse: un documento (tipado
  o raw), un evento o una declaración de numeración de un emisor fuera del
  conjunto permitido responde `422 sifen.environment_not_allowed` antes de
  reservar un número o guardar nada; un reintento idempotente sigue devolviendo
  el documento existente.
- El ambiente de un emisor queda fijo cuando emitió: con un documento o evento
  en cualquier estado, una serie con números usados o un ajuste de numeración,
  cambiarlo responde `409 emitters.tax_environment_locked`.
- Documentos y eventos registran su ambiente (`sifen_environment`, expuesto en
  las respuestas), tomado del emisor al crearse (revisión `20261129_18`, que
  completa las filas existentes desde su emisor). Antes de enviar, el worker
  comprueba que registro, emisor, instalación y servidor coincidan. Antes de
  cualquier llamada por un documento firmado (envío, reenvío, conciliación,
  consulta y `/reconcile` de la API, cancelación y nominación y su consulta de
  `xContEv`), el QR del XML firmado tiene que ser el del ambiente de esa
  llamada (`sifen.environment_qr_mismatch`). Cambia el endpoint raw deprecado
  de eventos (`POST /v1/emitters/{emitter_id}/events`, sólo administradores):
  un evento ligado a un documento que nunca se firmó se rechaza al prepararse
  con `sifen.environment_qr_mismatch` (`details.qr_present: false`), cuando
  antes se enviaba.
- Migración desde otro sistema: `PUT
  /v1/emitters/{emitter_id}/numbering/{document_type}/{establishment}/{point}`
  con `last_number` declara el número más alto que usó el sistema anterior en
  una serie (factura, nota de crédito o de débito) y el próximo documento
  continúa desde ahí. Se puede corregir en cualquier sentido hasta que
  KilaSifen numera un documento de la serie, en cualquier estado; después
  responde `409 numbering.series_in_use`. Comparte los bloqueos de la emisión
  (emisor y secuencia), así que una declaración y una factura simultáneas no
  se mezclan, y cada cambio queda auditado en `document_numbering_adjustments`
  (migración `20261118_17`). `GET .../numbering` y `GET .../numbering/{...}`
  muestran el último número, el próximo (salteando lo inutilizado) y si la
  serie ya está en uso. Guía en el portal: "Migrar desde otro sistema".
- Evento de nominación de una factura emitida a un innominado (NT 14):
  `POST /v1/emitters/{emitter_id}/documents/{document_id}/nominate` con
  `motivo` y `receptor` (forma de `cliente`, sin innominado por la NT 27 ni
  B2G). Mismo ciclo que la cancelación (`0600`, webhook
  `document.nominated`); tras un intento incierto o un `4453` se consulta el
  CDC antes de reenviar (decisión F73). `GET /documents/{id}` de una factura
  muestra `data.nomination`, y una nota de crédito o débito sobre una factura
  innominada exige la nominación aprobada y el receptor nominado (2442).
- `informacion_emisor` en facturas y notas: se escribe en `dInfoEmi` (B005,
  hasta 3000 caracteres en una línea) y se imprime en el KuDE
  (`kude.informacion_emisor`).
- Alta de emisores desde el ERP (ADR-0003): el scope de consumidor
  `emitters:create` permite `POST /v1/emitters`, y el emisor queda siempre a
  nombre del consumidor de la credencial (`403 emitters.owner_not_allowed` si
  `owner_consumer_id` es de otro consumidor). Como RUC y `external_id` son
  únicos en toda la plataforma, se otorga sólo a integradores de confianza.
- `GET /v1/emitters` (`tenant:read`): lista los emisores del consumidor (con
  `platform:admin`, todos), con filtros `external_id`, `ruc` (con o sin DV) y
  `limit`. Sirve para recuperar un alta cuya respuesta se perdió.
- `POST /v1/emitters/{emitter_id}/jobs/{job_id}/retry` (`fiscal:write`): el
  ERP reencola un job de documento, evento o webhook de su emisor, igual que
  el reintento de la consola `/admin`.
- Consulta RUC para autocompletar: `taxpayer.dv` trae el DV calculado con el
  módulo 11 oficial (SIFEN no lo devuelve), y un `0160` sin detalle o un
  `0161`/`0162` se vuelve a consultar hasta dos veces, a los 2 y 4 segundos.
- `scripts/sifen_test_smoke.py`: prueba real contra el ambiente de test del
  SIFEN por el mismo camino que el worker (facturas, NC, ND, cancelación,
  inutilización, consultas y KuDE). Sólo habla con `sifen-test.set.gov.py`:
  borra en el proceso las direcciones de producción y rechaza cualquier otro
  host. Los datos del emisor van en `.sifen-test/` (fuera de git) y la
  contraseña del certificado se lee del Administrador de credenciales de
  Windows o se pide por teclado.
- API fiscal *headless* (`kilasifen.api`) sobre PostgreSQL, Redis/RQ y un
  outbox transaccional: emisores, certificados, timbrados, documentos
  tipados (factura, nota de crédito y nota de débito), eventos de
  cancelación e inutilización, consultas, KuDE, webhooks firmados y consola
  de administración.
- `SifenClient`, fachada de alto nivel del SDK para envío, consultas y
  eventos.
- `kilasifen.engine.sdk.catalogos.monedas()` y `descripcion_moneda()`: los
  códigos ISO 4217 de `Monedas_v150.xsd` con su nombre oficial.
- Registro de esquemas determinista para validar contra los XSD.
- Utilidades de *polling* para lotes y para la consulta asíncrona de DTE.
- Engine, lotes: `TransmisionDE.enviar_lote_xml` (y `SifenClient.enviar_lote_xml`)
  envía en lote `rDE` ya firmados. `ConsultaSIFEN.consultar_lote(cdc=...)`
  consulta un lote por uno de sus CDC cuando no llegó el número de lote
  (XSD `WS_SiConsLote_v141.xsd`, `dCDC`; Guía de mejores prácticas de la DNIT,
  oct-2024, p. 6, punto 3). `kilasifen.engine.sdk` exporta `LoteResult`,
  `LoteDocumentResult`, `require_lote_protocol`, `classify_lote_response`,
  `lote_document_results`, `consulta_de_result` y `SifenLoteError`.
  `kilasifen.engine.transmision.de` expone `MAX_BYTES_MENSAJE_LOTE` y
  `NOMBRE_ARCHIVO_LOTE`.
- Engine: `SifenExperimentalWarning` y
  `kilasifen.engine.transmision.config.SERVICIOS_EXPERIMENTALES`.
- Ejemplos ejecutables en `docs/examples/`.
- `SifenRequestNotSentError` (subclase de `SifenTransportError`, exportada en
  `kilasifen.engine.sdk`): el transporte la lanza cuando la falla prueba que
  la solicitud nunca llegó al SIFEN (DNS, conexión rechazada o inalcanzable,
  tiempo agotado al conectar, handshake TLS fallido). Los errores que pueden
  ocurrir después de enviar el cuerpo (timeout de lectura, conexión cortada,
  respuesta truncada) siguen siendo `SifenTimeoutError` o
  `SifenTransportError`. Un `requests.ConnectTimeout` ahora se informa con
  esta excepción y ya no como `SifenTimeoutError`.
- Migración `20261001_15` (sobre `20261001_11`): `documents` suma
  `sifen_approved_at`, `sifen_protocol`, `sifen_messages`,
  `retryable_server_error` y `timbrado`. Las filas anteriores toman
  `timbrado` del `dNumTim` de su XML firmado (o generado); solo un documento
  que nunca se armó queda en NULL.
- Estado de documento `inutilized` (los webhooks nuevos de las transiciones
  figuran en Breaking changes).
- Avisos de plazo en `error_snapshot.deadline_alerts` del job (72 h desde
  `dFecFirma`, 720 h desde `dFeEmiDE`) y el log
  `worker.document_job.transmission_deadline`.
- Consulta por CDC: la respuesta suma `sifen_protocol`, `cancelled` y
  `events` (eventos registrados en `xContEv`). La reconciliación detecta una
  cancelación registrada en el SIFEN.
- Inutilización: campo `serie` (`dSerieNum`, NT 10 §1.7), `warnings` en la
  respuesta (`inutilization.extemporaneous`) y los `document_ids` del rango en
  el webhook `numbering.inutilized`.
- API: cada entrada de `details.errors` de un `422 request.validation_failed`
  que incumple una regla fiscal con nombre trae `code` (por ejemplo
  `documents.cliente.tipo_contribuyente_required`); `loc`, `message` y `type`
  no cambian y los errores de formato del contrato no llevan `code`. Las
  reglas del receptor, los montos y el código de seguridad comparten
  `kilasifen.domain.common.errors.FiscalRuleError`.
- Contrato OpenAPI: cada respuesta exitosa declara su `data` con los modelos de
  respuesta (`CreatedDocumentEnvelope`, `DocumentWithJobEnvelope`, ...) sin
  cambiar el JSON; el `200` del reintento idempotente declara su body; `/xml`
  y `/kude` declaran `application/xml` y `application/pdf`; cada operación
  indica su scope y cada respuesta, el header `X-Correlation-ID`; la carga de
  certificados declara `415`.

### Changed

- El KuDE imprime el ambiente que registró el documento y rechaza uno
  desconocido con `422 sifen.environment_unknown` en lugar de rotularlo como
  producción.
- `PreloadedWorker`: el worker de RQ carga el código de los jobs y compila los
  XSD una sola vez, antes de bifurcar cada job; antes cada documento, evento o
  webhook pagaba alrededor de 1 s de imports. Compose y el runbook de Railway
  lo usan; en un servicio ya creado alcanza con la variable `RQ_WORKER_CLASS`.
  `kilasifen.engine.sdk.validation.precargar_esquemas` compila los XSD de las
  raíces pedidas, y el módulo pasó sus docstrings a español.
- Índices para las búsquedas que hace cada pedido (revisión `20261008_16`): el
  job de un documento, los jobs de un emisor, la clave por prefijo, los
  documentos de un emisor por fecha o por CDC y los eventos de un documento.
  Listar documentos lee todos sus jobs en una sola consulta; antes hacía una por
  documento y sin índice (con 300 000 jobs, 1,5 s por página de 50).
- Las claves de consumidor se verifican con SHA-256 y no con PBKDF2 (ADR-0004):
  un pedido autenticado pasa de unos 61 ms a 4 ms de servidor. Las claves
  guardadas con PBKDF2 pasan solas a SHA-256 en su primer uso. Las claves de
  arranque siguen con PBKDF2, que se calcula una vez por proceso y no en cada
  pedido.
- La consulta RUC distingue `status: error` (cualquier código que no sea
  `0502` ni `0500`, por ejemplo `0501`) de `not_found` (`0500`, el RUC no
  existe); antes los dos salían como `not_found`. Si SIFEN no contesta la
  consulta, la API responde `503 queries.sifen_unavailable` en lugar de
  `500 server.internal_error`.
- Una credencial de consumidor admite hasta cinco scopes (antes cuatro), para
  que una sola clave de ERP pueda tener los cinco de consumidor.
- El transporte SOAP admite `close()` y uso como *context manager*, con
  timeouts, reintentos de consultas y reutilización de la sesión.
- Engine: la consulta DTE sincrónica y asincrónica (`consultar_dte`,
  `consultar_dte_async`) queda marcada como experimental y emite
  `SifenExperimentalWarning`. Solo existen sus XSD: su dirección, sus códigos
  y sus plazos no figuran en el Manual Técnico v150 (§7.10, p. 41), en las
  notas técnicas 01 a 27, en la Guía de mejores prácticas (p. 5), en la Guía
  de pruebas (feb-2026, p. 6) ni en la FAQ de la DNIT (decisión F66).
- El estado del PKCS12 se reutiliza entre firmas repetidas.
- La CI valida además los artefactos wheel/sdist y la API pública.
- `import kilasifen.engine` funciona sin ningún extra instalado: `requests`,
  `cryptography`, `lxml` y el cliente SOAP de xsdata se importan recién al
  firmar o transmitir. `sign_xml` y las operaciones de transmisión que no
  firman lanzan un `ImportError` que indica qué extra instalar
  (`kilasifen[sign]` o `kilasifen[transmision]`). No pasa lo mismo en todos
  los caminos: `BindingMixin.validate_xml` deja pasar el `ImportError`
  genérico de `lxml`, y si la firma ocurre dentro de `enviar_de`/`enviar_lote`
  o directamente en `kilasifen.engine.sdk.signer`, la dependencia faltante
  llega como `SifenSignatureError`.
- `ConsultaSIFEN.consultar_de` exige un CDC de exactamente 44 dígitos ASCII
  (`0` a `9`) y lanza `ValueError` en otro caso. Antes también se aceptaban
  dígitos Unicode de otros sistemas de escritura.
- `TransmisionBase` y sus subclases lanzan `ValueError` al construirse si
  `max_retries` es negativo. El valor por defecto sigue siendo `0`.
- Los envíos con efecto fiscal (`TransmisionDE.enviar_de`, `enviar_de_xml`,
  `enviar_lote` y los envíos de `TransmisionEvento`) solo se reintentan ante
  `SifenRequestNotSentError`, aunque `max_retries` sea mayor que `0`: un
  timeout de lectura, un corte de conexión o un 5xx sin cuerpo XML salen en
  el primer intento. Antes, con `max_retries > 0`, esos errores provocaban un
  reenvío que podía duplicar la operación. `ConsultaSIFEN` conserva la
  política anterior y reintenta también esos errores.
- Un SOAP Fault (en HTTP 200 o 5xx), el sobre de otra operación, HTML de un
  proxy o un cuerpo que no se puede leer ya no escapan como `ParserError` o
  `TypeError` de xsdata: `enviar_de`, `enviar_de_xml`, `enviar_lote`,
  `enviar_evento` y todas las consultas lanzan
  `SifenUnexpectedResponseError` (subclase de `SifenTransportError`, es
  decir, resultado incierto). La excepción gana el atributo `raw_body`, con
  el comienzo del cuerpo recibido (hasta 4096 caracteres) como texto; no se
  incluye en el mensaje. Las respuestas se validan por el nombre de su raíz
  antes de parsearlas, y `consultar_ruc` reabre la conexión ante esta
  excepción en lugar de ante `ParserError`.
- Plataforma: la espera por el bloqueo de la fila del emisor (`SELECT ... FOR
  UPDATE`) queda acotada a 5 segundos en PostgreSQL (`lock_timeout` local a
  la transacción, restaurado después). Si se agota, la API responde `503`
  con el código `emitters.lock_timeout`, igual que `numbering.lock_timeout`
  en la numeración. En los workers, el job conserva su estado (`queued` o
  `retry_scheduled`), anota la categoría `emitter_busy` y se vuelve a
  despachar 30 segundos después, sin gastar un intento ni tocar el documento
  o el evento; así un reintento manual de un documento o evento `failed`, que
  solo reabre un job `queued`, no se pierde. En SQLite no cambia nada.
- Plataforma: las consultas de documento y de RUC y el endpoint `reconcile`
  ya no toman el bloqueo de la fila del emisor, así que no lo retienen
  mientras esperan al SIFEN. Después de la respuesta, la reconciliación
  relee el documento con `SELECT ... FOR UPDATE` y decide sobre el estado
  confirmado: si un worker registró un resultado mientras tanto, ya no se
  pisa.
- Plataforma: cada intento de emisión de un documento usa dos
  transacciones y no retiene ninguna, ni bloqueos de filas, mientras espera
  al SIFEN. La primera bloquea emisor, documento y job, cuenta el intento y
  confirma en la base el XML generado, el firmado, el `rEnviDe` exacto que va
  a viajar y el CDC, con el documento en el estado nuevo `submitting`. La
  segunda toma los bloqueos en el mismo orden (emisor, sin límite de espera
  para no perder la respuesta del SIFEN; después documento y job, releídos
  con `FOR UPDATE`) y registra el resultado sin pisar un estado terminal
  escrito mientras tanto. Los webhooks de estado se publican dentro de un
  savepoint: un error de base al publicar se registra en el log y ya no
  puede descartar el resultado (en PostgreSQL, la transacción abortada
  convertía el `COMMIT` en un `ROLLBACK` silencioso). Antes todo el job era una
  sola transacción confirmada después del SOAP: una caída, un `ParserError`
  o cualquier excepción que no fuera `SifenError` perdía el XML, el CDC y el
  contador de intentos, y el bloqueo del emisor se mantenía durante la
  llamada.
- Plataforma: el `rEnviDe` que se guarda en `sifen_request_xml` es el que se
  envía, con su `dId` real (antes se guardaba uno armado con `dId` 1 y se
  enviaba otro).
- Plataforma: los fallos del envío se clasifican. Si la falla prueba que la
  solicitud no salió (`SifenRequestNotSentError`, transporte cerrado), el
  documento vuelve a `queued` y el próximo intento reenvía el mismo request,
  sin consultar; al agotar los intentos el job queda `failed`
  (`retry_exhausted`) y el documento `queued`, listo para un reintento
  manual. Cualquier otro fallo (timeout, conexión cortada, SOAP Fault,
  respuesta ilegible, `ParserError`, error de programación) deja el resultado
  incierto: `retry_pending` y reconciliación por CDC. Ninguna falla de la
  llamada al SIFEN escapa del worker sin registrarse; una falla de la base de
  datos en la primera o en la segunda transacción sí escapa y deja el job
  `processing` y el documento `submitting`. Un intento incierto que agota el
  presupuesto pasa a `reconciliation_required` (antes podía quedar `failed` y
  un reintento manual lo reenviaba). Un documento que quedó en `submitting`
  (el worker murió, o falló la base al registrar) se reconcilia por CDC en el
  intento siguiente, que hoy tiene que lanzar alguien (un operador desde la
  consola o el ERP con `POST .../jobs/{job_id}/retry`): ningún proceso retoma
  esos jobs solo.
- Plataforma: los eventos (cancelación e inutilización) siguen el mismo
  esquema de dos transacciones. El worker guarda el grupo firmado
  (`signed_xml`, antes vacío) y el `rEnviEventoDe` exacto con el evento en
  `submitting` antes de enviarlo, y registra el resultado en una segunda
  transacción (emisor, evento y job, en ese orden, con los webhooks en un
  savepoint), sin retener el bloqueo del emisor durante la llamada. Un
  request que no salió deja el evento en `queued` (`transport_not_sent`);
  cualquier otro fallo, en `retry_pending` (`transport`). Una respuesta de
  eventos que no es `rRetEnviEventoDe` (SOAP Fault, HTML, cuerpo truncado)
  ahora es `SifenUnexpectedResponseError`, resultado incierto, y ya no un
  error de validación que marcaba el evento como `failed`. El reintento de
  una inutilización incierta sigue reenviándola, como antes; el de una
  cancelación o una nominación consulta antes el CDC (decisiones F70 y F73). Mientras un evento sigue
  en `submitting` y no pasaron cinco minutos desde que se guardó su request
  (el intento anterior puede seguir esperando al SIFEN), un intento nuevo
  del mismo job (reintento manual, despacho duplicado) no firma ni envía
  nada: el job conserva su estado, anota `attempt_in_flight` y se vuelve a
  despachar cuando vence esa ventana.
- Plataforma: el outbox ya no da por publicado un job cuando RQ todavía
  informa como `started` una ejecución anterior con el mismo id. Antes
  devolvía ese registro y marcaba la fila como publicada, así que un
  reintento manual de un job cuyo worker había muerto se perdía en silencio
  (el job quedaba `queued` y el documento `submitting`). Ahora la publicación
  se posterga (`jobs.outbox.publish_deferred`) con el backoff habitual del
  outbox hasta que RQ termina esa ejecución o la marca fallida.
- Plataforma: los workers de RQ y el proceso del outbox configuran el mismo
  logging JSON que la API (`configure_logging`, nivel de
  `KILA_SIFEN_LOG_LEVEL`) la primera vez que corre un job o arranca el
  sweeper. Antes solo inicializaban Sentry y sus `logger.info` se perdían
  (los errores salían como texto plano por el `lastResort` de Python). Las
  líneas propias de RQ (`rq.worker`) conservan su formato y ya no se
  duplican.
- La firma de un `rDE` ya no se invalida al armar el `rEnviDe` (defecto P3).
  `_build_enviar_de_request_xml` inserta el `rDE` como texto, con sus propias
  declaraciones de namespace y sus prefijos, en lugar de moverlo como árbol
  lxml (lxml quitaba las declaraciones repetidas en el padre y reexpresaba un
  `rDE` prefijado en el namespace por defecto). Además, `enviar_de` y
  `enviar_lote` serializan el binding con el namespace del SIFEN por defecto,
  sin el prefijo `ns0:`, antes de firmar. La firma verifica dentro del
  `rEnviDe` tanto con `enviar_de(rde)` como con `enviar_de_xml` de un `rDE`
  firmado con o sin prefijos. Cambia la forma textual del `rEnviDe`: el `rDE`
  repite `xmlns="http://ekuatia.set.gov.py/sifen/xsd"` antes de
  `xmlns:xsi` (la cabecera habitual de un `rDE` del SIFEN), y un `rDE`
  prefijado conserva su prefijo en lugar de pasar al namespace por defecto.
- El firmador PKCS12 acepta `bytearray` y `memoryview`, además de `bytes`,
  para el contenido del certificado, la contraseña y el documento a firmar.
- El autor declarado en los metadatos del paquete es "The KilaSifen Authors".
- Python 3.10 vuelve a estar soportado como declara `requires-python`: el
  código y los tests usan `timezone.utc` en lugar de `datetime.UTC` (3.11+), y
  `fecha_emision` acepta el sufijo `Z`, que `datetime.fromisoformat` solo
  interpreta desde 3.11. La suite completa pasa con `datetime.UTC` borrado.
- La API responde con el envelope de error documentado (`code`, `category`,
  `message`, `correlation_id`, `details`) también ante errores del framework:
  validación del request (`422 request.validation_failed`, con los campos en
  `details.errors` y sin devolver el valor enviado), ruta inexistente
  (`404 request.route_not_found`), método no permitido
  (`405 request.method_not_allowed`, conserva `Allow`) y fallos inesperados
  (`500 server.internal_error`, con `X-Correlation-ID`). Antes salían como
  `{"detail": ...}` o como texto plano. El contrato OpenAPI declara
  `ErrorEnvelope` en las respuestas `401`, `403`, `404`, `422`, `429` y `503`
  de las rutas autenticadas, más `409` y `413` (`request.body_too_large`) en
  los grupos de rutas que modifican recursos, y ya no publica
  `HTTPValidationError`.
- El `429` del límite por credencial (`limits.rate_exceeded`,
  `limits.concurrency_exceeded`) trae el header `Retry-After`, como ya lo
  traía el límite previo a la autenticación, y el contrato OpenAPI lo declara
  en todas las respuestas `429`.
- SDK TypeScript: `timeoutMs` y la señal de quien llama cubren también la
  lectura del body. Antes dejaban de valer al llegar los headers, y una
  respuesta cuyo body no terminaba dejaba la llamada colgada sin límite.
- SDK TypeScript: una respuesta de error sin envelope (por ejemplo el `502`
  HTML de un proxy) ya no se reporta como
  `KilaSifenConnectionError("sdk.invalid_response")` no reintentable, sino con
  el código nuevo `sdk.http_error`, que conserva `status` y `correlationId` y
  es reintentable para `408`, `425`, `429` y `5xx`. `KilaSifenConnectionError`
  suma las propiedades `status` y `correlationId` (`null` cuando no aplican).
  Los envelopes de error de cualquier `4xx`, incluido `422`, siguen llegando
  como `KilaSifenError` con sus `details`.
- Las rutas de emisores (`GET`, `PATCH`, `deactivate`, `health`) verifican el
  scope con las mismas dependencias que el resto de la API, así que lo hacen
  antes de validar el body: un `PATCH` con scope insuficiente y body inválido
  responde `403 auth.insufficient_scope` (antes `422`). `/v1/auth/check` pasa
  a su propio router, con la misma ruta y las mismas respuestas.
- Textos del contrato OpenAPI en español (descripciones de error, esquema de
  API key, header `X-Kila-Test-Outcome`, health y docstrings de los schemas).
- SDK TypeScript: `SandboxOutcome` acepta los cinco resultados del contrato
  (suma `transport_timeout` y `accepted_but_response_lost`); nuevos tipos
  `ValidationErrorItem`, `ValidationErrorDetails` e `IssueMotive`
  (`motivo_emision`). `LICENSE` y `package.json` nombran a «The KilaSifen
  Authors».

### Fixed

- Un evento cuyo envío fue incierto (timeout, respuesta ilegible) sigue
  `retry_pending` si el reenvío siguiente no llega a salir. Antes volvía a
  `queued` y se olvidaba la duda: una inutilización que después recibía `4066`
  quedaba `rejected` aunque el primer envío pudo registrarla, el intento
  siguiente de una cancelación o nominación se reenviaba sin consultar antes
  el CDC, y un evento que agotaba los intentos así quedaba `failed` en lugar
  de `reconciliation_required`.
- El KuDE de una venta a crédito en cuotas imprime la cantidad de cuotas en
  «Datos de la operación», y `GET .../kude/data` la devuelve en
  `datos_generales.cantidad_cuotas`. Antes se leía `dCantCuoCre`, un elemento
  que el XSD v150 no tiene (es `dCuotas`, E644), y el valor era siempre nulo.
- El timbrado de un documento asociado impreso (`documento_asociado.timbrado`,
  `dNTimDI`) se escribe tal como llega. Antes pasaba por un entero y perdía
  los ceros iniciales: `01234567` salía como `1234567`, que el XSD rechaza
  (8 caracteres), y la plataforma fallaba al validar su propio XML.
- Los pagos de una operación en moneda extranjera que suman exactamente
  `dTotGralOpe` (o `monto_entrega_inicial`) ±0,50 se aceptan también cuando
  hay pagos en guaraníes o en otra moneda. Antes cada uno se dividía por
  `tipo_cambio` con 60 dígitos y la suma de esos cocientes podía quedar apenas
  fuera de la tolerancia: 76.975 + 76.975 + 572.400 PYG para 100 USD a 7.300
  respondía `422` con `documents.condicion_operacion.formas_pago.total_mismatch`.
  La suma ahora es exacta; fuera del límite exacto ningún resultado cambia.
- `POST /v1/emitters/{emitter_id}/jobs/{job_id}/retry` (y el reintento de la
  consola) ya no vuelve a encolar el job de un documento que no admite más
  intentos: aprobado, cancelado, inutilizado o rechazado en firme por el
  SIFEN. Responde `409 jobs.retry_not_allowed` y deja el job como estaba.
  Antes respondía `200`, borraba el `error_snapshot` y el worker descartaba
  el job sin cerrarlo: quedaba `queued` para siempre y, por estar en cola,
  el número del documento rechazado ya no se podía inutilizar
  (`409 events.inutilize.range_already_used`) y, si era una nota, tampoco se
  podía cancelar la factura a la que estaba asociada. La ruta declara ahora el
  `409` en el contrato OpenAPI.
- Un `motivo` de cancelación o de inutilización con saltos de línea o
  tabulaciones, o con menos de 5 caracteres sin contar los espacios de los
  extremos, responde `422 request.validation_failed` (con
  `events.invalid_motivo_whitespace` o `events.invalid_motivo_length` en
  `details.errors[].code`). Antes pasaba la validación y fallaba al armar el
  evento, con `500 server.internal_error`. La nominación ya rechazaba los
  saltos de línea; ahora también el motivo en blanco.
- Una `X-API-Key` con caracteres fuera de ASCII responde
  `401 auth.invalid_api_key`. Antes la comparación con las claves bootstrap
  lanzaba `TypeError` y la solicitud terminaba en `500`, sin autenticarse.
- La descripción de `event_subscriptions` en el contrato OpenAPI nombra los
  tipos que la plataforma emite: suma `document.nominated` y
  `numbering.inutilized` (la inutilización no llega bajo `document.*`) y quita
  `document.submitted`, `document.inutilized` y `document.updated`, que ningún
  flujo publica.
- Las consultas al SIFEN de la API (RUC y CDC) ya no retienen su transacción
  ni su conexión a la base mientras el SIFEN responde: una ráfaga de
  autocompletados de RUC podía agotar el pool (15 conexiones por proceso) y
  frenar todas las rutas.
- Engine: los mensajes al SIFEN salen sin prefijos de namespace
  (`<rEnviConsRUC xmlns="http://ekuatia.set.gov.py/sifen/xsd">`), como pide
  el MT v150 §7.2. Antes la consulta RUC, la consulta por CDC de la
  plataforma, las consultas de lote, el envío por lote y `enviar_evento`
  salían con `ns0:`.
- KuDE: la razón social, los nombres, las descripciones de ítem y las
  direcciones se parten en líneas dentro de su celda en lugar de recortarse o
  de dibujarse sobre la columna vecina. Con el literal de prueba de la Guía
  (84 caracteres) el nombre del emisor tapaba su RUC y la descripción tapaba
  los importes; dos escenarios golden de NC también desbordaban. El bloque del
  emisor toma la altura de su columna más alta.
- Un rechazo de siRecepDE cuyo único código es `0160` y no trae detalle de
  validación («XML Mal Formado.») ya no es definitivo: el mismo `rDE` firmado
  se reenvía como ante `0161`/`0162` (decisión F67; MT v150 §12.2.6 y §6.5).
  El ambiente de pruebas respondió ese `0160` a pedidos válidos que pasaron
  segundos después. Un `0160` con detalle sigue siendo definitivo.
- La lectura de `xContenDE` acepta la forma que mandó el ambiente de pruebas:
  `rDE`, `dProtAut` y `xContEv` sin `rContDe` y una declaración XML dentro de
  cada `xEvento`. Antes devolvía «sin contenedor»: una cancelación incierta
  nunca se veía registrada (decisión F70) y la consulta por CDC no traía el
  protocolo. Cada evento conserva el protocolo y el estado de su propia
  respuesta, no los del primero.
- Engine: `enviar_lote` arma el lote con el formato oficial (decisión F65).
  Antes unía los `rDE` con saltos de línea, los codificaba en base64 a mano y
  el binding volvía a codificarlos, sin ZIP ni `rLoteDE`: el SIFEN lo tomaba
  como contenido no válido (`0301` o bloqueo del RUC). Ahora `xDE` lleva un
  ZIP con una sola entrada `.xml` que contiene una única declaración UTF-8, la
  raíz `<rLoteDE>` sin namespace y de 1 a 50 `rDE` sin declaración, con su
  `xmlns` y sin nada entre etiquetas, codificado en base64 una sola vez (MT
  v150 §7.2.1, §7.2.2.2, §7.2.4 y §9.2; Guía de mejores prácticas, oct-2024,
  pp. 4, 6-9; XSD `WS_SiRecepLoteDE_v141.xsd`). Antes de enviar valida el
  mismo `iTiDE` y RUC emisor, que no se repitan CDC y el tope de 1000 KB del
  mensaje (Guía p. 6).
- Engine: la espera de lotes trataba `0300` (código de recepción) y `0360`
  (lote inexistente) como pendientes y terminaba en `0361`, el único estado
  realmente pendiente, consultando cada 2 s durante 120 s. Ahora sigue el MT
  v150 (Tabla F, p. 49; §12.3.3) y la Guía (pp. 6, 9 y 10): solo consulta
  tras un `0300` con `dProtConsLote`; `0361` es el único pendiente; `0362`
  devuelve el detalle de cada DE; `0360`, `0363`, `0340` y `0320` son
  errores; con `0364` o pasadas 48 h consulta cada CDC con siConsDE, y las
  consultas van a los 10 minutos y después cada 10 minutos (decisión F66).

- Respuestas del SIFEN: `dEstRes` y `dProtAut` se leen tanto de `rProtDe`
  (XSD) como de `gResProc` (Manual Técnico), y se guardan `dProtAut`,
  `dFecProc` y todos los `gResProc`. La respuesta cruda se guarda tal como
  llegó.
- `sifen_async.can_resend_same_cdc` solo devuelve `True` para un DE
  rechazado: reenviar un CDC aprobado da `1001`/`1002`.
- La consulta por CDC guarda para auditoría el request que viajó, con su
  `dId` real, y lee el contenedor `rContDe` (escapado o embebido).
- Una cancelación que recibe `4003` («ya se encuentra con un evento que se
  está requiriendo nuevamente», MT v150 §11.6.1) ya no queda `rejected` con
  el documento `approved`: si la consulta por CDC no muestra la cancelación
  en `xContEv`, el evento queda `reconciliation_required`. Lo mismo ocurre
  con `4002`/`4003`/`4009`/`4010` cuando el `xContenDE` de la consulta no se
  puede leer.
- Inutilización por timbrado: un documento firmado con otro timbrado (según
  el `dNumTim` de su XML) ya no choca con el rango ni pasa a `inutilized`
  (1109 es por timbrado, MT v150 §12.4 C007).
- Los códigos `1001`/`1002` y `0161`/`0162` se buscan en todos los
  `gResProc` de un rechazo, no solo en el primero.
- Fiscal (DECISIONES F10-F14, F20-F22, F24, F30-F34): `dCodSeg` aleatorio con
  CSPRNG y persistido por documento (MT v150 §10.3), `dFecFirma` con la hora
  real de la firma y chequeos previos de 1004/2450 (RG 23/2019 Art. 13), ventana
  de `dFeEmiDE` (1150/1151/1156), `gEmis` sin valores inventados y con la
  misma fuente que el CDC (1000/0142/1101), receptor según las NT 03, 10, 23,
  24 y 26, `gRespDE` según el XSD, RUC del certificado leído también del
  SubjectAlternativeName con DV verificado (MT v150 §7.5) y hora oficial con
  offset fijo UTC−03:00 (Ley 7354/2024). Migraciones `20261001_09`,
  `20261001_10` y `20261001_11`.
- Fiscal (DECISIONES F50-F51): QR con los literales del XML firmado y el
  parámetro `dNumIDRec` para receptores no contribuyentes (MT v150 §13.8.2;
  NT 23 §1.1); `dCarQR` de las cinco muestras del engine y del golden
  `factura_b2c_iva_mixto` regenerados; el XML sin firmar lleva un marcador
  neutro en `dCarQR` en lugar de un QR falso. KuDE con el QR en la primera
  página, páginas `n/total`, filas y totales sin cortar entre páginas,
  *quiet zone* de al menos 4 módulos y del 10% del ancho (MT v150 §13.3 y
  §13.8.1), «Total en Guaraníes» = F023 fuera de PYG (MT v150 §13.4.3,
  NT 08), fecha de inicio del timbrado como DD-MM-AAAA (NT 10 §1.11) y
  cantidades y montos impresos con todos los dígitos del XML firmado, sin
  redondear (MT v150 §13.2 y §6.6): sólo cambian los separadores (`.` de
  miles, `,` decimal) y un número largo sigue en la línea siguiente en lugar
  de cortarse. Los totales muestran también F003 (`dSubExo`) y, cuando no
  son cero, F013 (`dRedon`) y F025 (`dComi`), para que los subtotales
  impresos sumen como en el XML; `/kude/data` suma
  `totales.subtotal_exonerado`, `totales.redondeo` y `totales.comision`.
- El constructor de XML tipado ya no rechaza textos que contienen «ds:»
  (por ejemplo «Brands: X»): sólo una etiqueta o declaración `ds:` real.
- Docker Compose: `worker`, `outbox` y `migrate` deshabilitan el
  `HEALTHCHECK` HTTP (`/v1/health`) que heredaban de la imagen. Ninguno sirve
  HTTP, así que Docker los marcaba `unhealthy` aunque funcionaran. La API lo
  conserva.
- Docker Compose: Redis guarda sus datos con AOF (`appendfsync everysec`) en
  el volumen `kila-redis-data`. Antes un reinicio del contenedor perdía los
  jobs encolados, los leases y el heartbeat del outbox. `docker compose down -v`
  borra también este volumen.
- CI: el job `platform-tests` corre también `tests/domain`, que ningún job
  ejecutaba. `tests/test_deployment_artifacts.py` falla si una carpeta de
  pruebas queda fuera de ese job.
- CI: el workflow corre en los pull requests contra cualquier rama, no solo
  contra `main`. Se mantienen el push a `main` y la corrida semanal.
- CI: el job `docs-site` instala pnpm con `pnpm/action-setup` antes de
  `actions/setup-node`. Con `cache: pnpm`, `setup-node` necesita pnpm ya
  instalado, y el paso `corepack enable` corría después.
- Runbook de Railway (`docs/DEPLOYMENT.md`):
  - agrega el servicio `outbox`, que faltaba aunque `/v1/ready` exige su
    heartbeat en staging y production;
  - el start command del worker va envuelto en `/bin/sh -c "exec ..."`.
    Railway corre en forma exec los start commands de servicios con
    `Dockerfile` y no expande `$KILA_SIFEN_REDIS_URL`. La API deja el start
    command vacío y usa el `CMD` del `Dockerfile`, que ya expande `$PORT`;
  - el healthcheck de Railway pasa de `/v1/ready` a `/v1/health`. Railway lo
    consulta sólo al desplegar y lo da por fallido a los 300 s; con
    `/v1/ready` el primer deploy de la API fallaba siempre, porque worker y
    outbox se crean después;
  - documenta el orden de despliegue (Railway no ordena los deploys por push),
    `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` para API y worker (el default es
    0 s) y la URL `postgresql+psycopg://` armada con las variables `PG*`.
- `.env.example` y el README explican qué proceso lee
  `KILA_SIFEN_DOCUMENT_AUTO_ENQUEUE` (la API) y
  `KILA_SIFEN_DOCUMENT_PUBLISH_WEBHOOKS` (el worker) y qué se pierde si quedan
  en su default `false`. El default del código no cambia.
- `docs/operations`: rotación de la clave Fernet y ciclo de vida de jobs
  incluyen el outbox y los interruptores `KILA_SIFEN_DOCUMENT_AUTO_ENQUEUE` y
  `KILA_SIFEN_DOCUMENT_PUBLISH_WEBHOOKS`.

### Security

- Firmador XMLDSig (`kilasifen.engine.sdk.signer`) reescrito desde la
  especificación:
  - rechaza documentos con `DOCTYPE` y parsea sin resolver entidades, sin
    acceso a la red y sin cargar DTD;
  - no modifica el árbol `lxml` que recibe: firma una copia parseada de nuevo;
  - si un ancestro declara un prefijo para el namespace XMLDSig
    (`xmlns:ds`), la `Signature` mantiene su propia declaración por defecto y
    la firma sigue verificando.
- La transmisión ya no escribe en disco la clave privada del emisor sin
  cifrar. El PEM temporal del TLS mutuo pasa a ser PKCS#8 cifrado con una
  contraseña aleatoria por instancia que solo vive en memoria, y se carga con
  `ssl.SSLContext.load_cert_chain` desde un `HTTPAdapter` propio
  (`kilasifen.engine.transmision.conexion`). Si el proceso muere antes de
  borrar el archivo, la clave que queda no se puede usar. La sesión ya no
  usa `Session.cert` y sigue verificando el certificado del servidor.
- El replay de webhooks ya no permite forjar eventos: antes, una credencial
  con sólo `tenant:write` podía enviar cualquier `event_type` y `payload`
  firmados con el HMAC del endpoint (por ejemplo, un `document.approved`
  falso). Ahora sólo reenvía entregas existentes del mismo emisor, y el evento
  de prueba `webhook.test` tiene `data` fija fuera de los espacios fiscales.
  Las entregas creadas con el contrato anterior quedan almacenadas sin cambios.
  El endpoint destino tiene que estar suscripto al tipo del evento
  (`409 webhooks.event_not_subscribed`), con las mismas reglas que al
  publicarlo, y la documentación pide ordenar por `occurred_at`, que el replay
  conserva.
- La ruta raw deprecada `POST /v1/emitters/{emitter_id}/documents` (sólo
  `platform:admin`) ya no funciona como oráculo de firma ni como canal de XML
  ajeno: rechaza `signed_xml` (también dentro de `typed_contract`) con
  `422 documents.raw.signed_xml_not_allowed` y exige que `generated_xml` sea un
  `rDE` sin `DOCTYPE` que valide contra el XSD oficial
  (`documents.raw.generated_xml_*`). Los hijos del `rDE` tienen que ser, en
  orden, `dVerFor`, un solo `DE`, una `Signature` opcional (la plataforma la
  reemplaza al firmar) y `gCamFuFD`, sin ningún otro elemento
  (`documents.raw.generated_xml_unexpected_element`). La validación usa una
  copia con una `Signature` de relleno, para que libxml2 valide también lo que
  sigue al `DE`. La firma referencia siempre el `Id` de ese `DE`: un `doc_id`
  distinto se rechaza con `documents.raw.doc_id_mismatch` y, si falta, se toma
  del `DE`. El worker vuelve a aplicar la misma política antes de firmar e
  ignora cualquier `signed_xml` del payload: sólo reutiliza el XML que la propia
  plataforma firmó en un intento anterior. La política se aplica después de la
  búsqueda por `Idempotency-Key` y `external_id`, así que el reintento de un
  documento raw creado antes de este cambio sigue recibiendo su replay `200`
  (o el mismo `409`) en lugar de un `422`.
  - Antes de desplegar, listar los documentos raw `queued` o `processing` cuyo
    `payload_snapshot` traiga `signed_xml` y ninguno firmado por la plataforma
    (`documents.signed_xml` vacío): el worker ahora los marca `failed`
    (`fiscal_validation`). Si alguno pudo llegar al SIFEN (una caída entre el
    envío y el commit), consultar su CDC en el SIFEN antes de desplegar.
- Las claves privadas descifradas ya no quedan residentes en los workers: los
  jobs de documentos y de eventos vacían la caché de firmadores PKCS12
  (`kilasifen.engine.sdk.signer.clear_pkcs12_signer_cache`) al terminar,
  también cuando fallan. Antes, un worker que no hace fork por job
  (`CrossPlatformSimpleWorker`, el de Windows) conservaba la clave de un
  certificado reemplazado o desactivado hasta el desalojo del LRU o un
  reinicio. Con el `rq worker` por defecto la caché ya moría con cada work
  horse. Cada job paga ahora una decodificación del PKCS12.
- Como defensa en profundidad, activar un certificado también vacía la caché
  del proceso de la API. Ese proceso no firma documentos ni eventos (los firman
  los workers), y la limpieza ocurre antes del commit de la activación.
- `SECURITY.md` deja un solo canal para reportar vulnerabilidades: el
  private vulnerability reporting de GitHub. Se quitó el correo del mantenedor
  anterior, que figuraba como segunda opción.
- SDK TypeScript: el cliente ya no sigue redirecciones (`redirect: "manual"`).
  Al seguir un `3xx` hacia otro host, `fetch` reenviaba el header `X-API-Key`
  (sólo quita `Authorization`), y con un `307`/`308` también el body fiscal.
  Un `3xx` llega ahora como `sdk.http_error`, no reintentable.
- SDK TypeScript: la API key vive en un campo privado real (`#apiKey`). Antes
  era una propiedad común en tiempo de ejecución y aparecía al registrar o
  serializar el cliente (`console.log(kila)`, `JSON.stringify(kila)`).

### Documentation

- Matriz de trazabilidad normativa en `docs/normativa/matriz.md`.
- Documentos de contribución y de política de seguridad.
- README, `CLAUDE.md` y la guía de API pública reescritos desde cero contra
  el código actual, con sus limitaciones conocidas.
- `errores.mdx` lista los valores de `category` (incluido `invalid_request`)
  y aclara que los `details.errors` de la ruta raw pueden citar valores del
  XML enviado.
- `docs/examples/kila_api_emit_document.py` (ruta raw, sólo admin) lee el
  `rDE` sin firmar de `KILA_RDE_XML_PATH` en lugar de enviar `<rDE/>`, que la
  ruta ahora rechaza, y muestra el código de un `422`.
- `errores.mdx` reescrita contra la API final (reglas fiscales, avisos,
  códigos frecuentes, errores del framework y qué declara el contrato) y nueva
  página `sdk-typescript.mdx`. El README del SDK está en español, con datos
  ficticios y los requisitos actuales (perfil fiscal, `tipo_contribuyente`).

## [0.1.1] - 2026-04-22

### Added

- stable top-level public API facade.

### Changed

- README normalization and public API documentation updates.
