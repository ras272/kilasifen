# ADR-0006: Ambiente SIFEN por emisor en una misma instalación

- Estado: aceptado
- Fecha: 2026-11-29
- Modifica: el sentido de `KILA_SIFEN_SIFEN_ENVIRONMENT` y la regla del sandbox
  (`X-Kila-Test-Outcome`), que dependía de `KILA_SIFEN_ENVIRONMENT`

El número sigue al ADR-0005 de la rama de la librería TypeScript, que todavía
no está en `main`.

## Contexto

El SIFEN tiene dos ambientes: el de pruebas (`sifen-test.set.gov.py`, sin
valor fiscal) y el de producción (`sifen.set.gov.py`, documentos fiscales
reales). Hasta ahora una instalación servía exactamente uno. El emisor ya
guardaba el suyo (`emitters.tax_environment`) y los gateways ya elegían el
servidor del SIFEN por el emisor, pero cada gateway se construía con el
ambiente de la instalación y rechazaba cualquier emisor de otro ambiente.
Había cuatro controles de igualdad: `_require_deployment_environment` en
`infrastructure/sifen/engine.py`, el de `prepare_event` en
`infrastructure/sifen/event.py`, el de `_run_consulta` en
`infrastructure/sifen/query.py` y `EmitterService._validate_tax_environment`
(`emitters.tax_environment_mismatch`). Los tres gateways resolvían el
servidor con `TEST if ambiente == "test" else PRODUCCION`: cualquier valor
distinto de `test` caía en producción.

Se quiere que una instalación en producción atienda a la vez emisores reales
y emisores de prueba. El caso concreto: el único emisor de la instalación de
hoy es una empresa cuyo certificado se prestó sólo para probar. Tiene que
seguir emitiendo contra el ambiente de pruebas cuando la instalación pase a
producción, y no puede tocar nunca el SIFEN de producción.

El costo de un error es asimétrico y real. Un documento de un emisor de
producción que va al ambiente de pruebas es una factura que el negocio cree
válida y no lo es. Uno de un emisor de prueba que va a producción es un
documento fiscal real emitido por accidente, con un certificado que nunca se
autorizó para eso.

## Decisión

### 1. Lo que permite una instalación

`KILA_SIFEN_SIFEN_ENVIRONMENT` deja de ser «el ambiente de la instalación» y
pasa a ser «hasta dónde puede llegar la instalación»:

| `KILA_SIFEN_SIFEN_ENVIRONMENT` | Emisores que acepta |
|--------------------------------|---------------------|
| `test`                         | sólo `test`         |
| `production`                   | `test` y `production` |

El validador de `kilasifen/config.py` no cambia: `production` sigue exigiendo
`KILA_SIFEN_ENVIRONMENT=production` y `KILA_SIFEN_ENABLE_PRODUCTION=true`, y
`staging` sigue limitado a `test`. No hay variables nuevas. Una sola función,
`allowed_tax_environments` (`domain/emitters/environments.py`), deriva el
conjunto permitido de ese valor, y todo lugar que pedía «igual a la
instalación» pide ahora «dentro del conjunto permitido». Un valor que no es
`test` ni `production` es un error (`sifen.environment_unknown`), nunca un
conjunto vacío ni un valor por defecto.

Lo que la instalación no alcanza se rechaza también al crearse, no sólo al
enviarse: un documento (tipado o por la ruta raw), un evento (cancelación,
inutilización, nominación o el alta genérica) o una declaración de numeración
de un emisor fuera del conjunto responde `422 sifen.environment_not_allowed`
antes de reservar un número o de guardar nada. Un reintento idempotente de un
documento que ya existe sigue devolviendo ese documento. `DocumentService`,
`EventService` y `NumberingSeriesService` reciben el alcance de la instalación
con la misma convención que `EmitterService` (`deployment_tax_environment`),
y `api/deps.py` y el worker les pasan `KILA_SIFEN_SIFEN_ENVIRONMENT`.

### 2. Ruteo

Toda llamada al SIFEN (recepción de DE, consulta de DE, consulta de RUC y
eventos) toma el servidor del `tax_environment` del emisor, por un único
mapeo explícito (`infrastructure/sifen/routing.py`):

| `tax_environment` | código del engine | servidor              |
|-------------------|-------------------|-----------------------|
| `test`            | `TEST` (2)        | `sifen-test.set.gov.py` |
| `production`      | `PRODUCCION` (1)  | `sifen.set.gov.py`    |

No hay rama `else`. Un valor fuera de la tabla responde
`sifen.environment_unknown`; uno fuera del conjunto permitido,
`sifen.environment_not_allowed`. Antes de abrir la conexión, el gateway
comprueba además que la dirección que resuelve el engine
(`engine.get_endpoint`) esté en el servidor oficial de ese ambiente
(MT v150 §7.10, p. 41): si no, `sifen.environment_host_mismatch` y no sale
nada. Esa comprobación ataja un código de ambiente invertido (el engine usa
`1` para producción y `2` para pruebas) o una tabla `ENDPOINTS` alterada en
tiempo de ejecución, que el engine admite a propósito.

Toda consulta tiene un emisor. La consulta de RUC usa el certificado de un
emisor (`QueryService.query_ruc`), así que sigue al emisor como todo lo
demás: un emisor de prueba no llega a producción por ningún camino.

### 3. El ambiente de un emisor queda fijo cuando emitió

Mientras un emisor no emitió, su ambiente puede cambiar (`PATCH`), dentro de
lo que permite la instalación. Después, cambiarlo responde
`409 emitters.tax_environment_locked` (con `details.tax_environment`, el
ambiente actual); repetir el mismo valor no es un cambio y se acepta. La
facturación real se hace con un emisor nuevo de producción y su timbrado
real, así que numeraciones y timbrados nunca se mezclan.

La propiedad que se protege es que ningún número, CDC ni evento de un emisor
exista en dos ambientes. Por eso «emitió» significa que existe al menos una de
estas filas del emisor (`EmitterRepository.has_issued`):

- un documento, en cualquier estado. Un documento reserva su número al
  crearse, aunque después falle; si se pudo firmar tiene CDC, y uno pendiente
  puede estar en el SIFEN.
- un evento, en cualquier estado: una cancelación o una nominación actúan
  sobre un CDC y una inutilización sobre un rango de números. Los rangos
  inutilizados (`inutilized_number_ranges`) cuelgan siempre de su evento.
- una serie de numeración con `last_number > 0`: esos números ya se usaron en
  un ambiente.
- un ajuste de numeración (`document_numbering_adjustments`): el integrador
  declaró números que otro sistema emitió en el ambiente del emisor.

Certificados, timbrados, webhooks y perfil fiscal no cuentan: son
configuración, no llevan número, CDC ni evento.

El cambio de ambiente toma el lock de la fila del emisor
(`get_status_for_update`) antes de mirar el historial. Crear un documento o
un evento y declarar una numeración toman ese mismo lock primero
(`require_active_emitter`), así que un documento creado en paralelo espera al
cambio o lo ve.

### 4. Cada documento y cada evento registran su ambiente

`documents.sifen_environment` y `events.sifen_environment` guardan el ambiente
al que pertenece cada fila, tomado de su emisor al crearla. La migración
`20261129_18` agrega las columnas, las completa desde el emisor de cada fila y
las deja `NOT NULL`. El repositorio la toma del emisor cuando quien guarda no
la declara y rechaza una que no coincida, así que al nacer nunca difiere de la
del emisor; después nadie la cambia.

La columna es `NOT NULL` y no tiene valor por defecto, a propósito: ningún
ambiente se supone en silencio. Por eso esta revisión no es compatible con el
código anterior, que no la escribe: con ella aplicada, cada documento o evento
que inserte la versión previa falla. Se aplica con la API, el worker y el
outbox de la versión anterior detenidos (`docs/DEPLOYMENT.md`, «Despliegues
posteriores»).

Antes de cualquier envío, el worker comprueba que el ambiente del documento,
el de su emisor y el servidor a usar coincidan y que la instalación lo
permita (`record_route` en `routing.py`). Un desacuerdo es una falla final y
ruidosa antes de cualquier llamada de red, nunca algo que lleve a un reenvío:
el job falla con la categoría `environment_refused`, el código y el detalle;
el documento queda `failed`, o pendiente si pudo haber llegado ya al SIFEN
(una conciliación por CDC). Sólo un operador, después de corregir los datos,
puede reintentar el job, y el reintento vuelve a pasar por el mismo control.

Los eventos también registran su ambiente. Una cancelación o una nominación
actúan sobre un CDC que tiene documento, pero una inutilización no tiene
documento: sin registro propio, su único dato de ambiente sería el emisor. Con
el registro, el worker comprueba evento, documento (si lo hay), emisor y
servidor igual que con los documentos, y lo mismo hace el envío directo sin
cola.

### 5. El sandbox sigue al emisor

`X-Kila-Test-Outcome` se acepta sólo para emisores con ambiente `test`, en
cualquier instalación, y para un emisor de producción responde
`422 sandbox.test_emitter_required` (`details.required_tax_environment`). El
runtime (`KILA_SIFEN_ENVIRONMENT`) ya no decide. La misma regla corre al
guardar la directiva (API), al leerla (worker) y al construir los simuladores
(`DeterministicSandboxTransport`, `DeterministicSandboxQueryGateway`): una
directiva guardada en un documento cuyo emisor es de producción se rechaza al
leerla, como falla final `environment_refused`, aunque haya llegado a la base
por otro camino.

Que el sandbox funcione en una instalación de producción para emisores de
prueba es parte de la decisión: esos documentos no tienen valor fiscal, y el
simulador nunca abre una conexión.

### 6. Defensa en profundidad

- El XML firmado lleva el QR de su ambiente (`consultas-test` o
  `consultas`, `engine.sdk.fiscal.QR_BASE_URLS`). Antes de cualquier llamada
  al SIFEN hecha por un documento firmado, `dCarQR` tiene que empezar con la
  dirección de consulta del ambiente al que va esa llamada; si no, o si el
  documento no tiene XML firmado, `sifen.environment_qr_mismatch` y no sale
  nada. Vale para el envío de un DE recién firmado, el reenvío del mismo DE,
  la conciliación por CDC del worker, la consulta y el `/reconcile` de la API,
  y la cancelación y la nominación de ese documento al prepararse, al
  enviarse y en la consulta de `xContEv` que las verifica. Así un DE firmado
  para un ambiente no se envía, no se consulta y no se da por resuelto con la
  respuesta del otro, aunque el registro y el emisor se hayan reescrito a
  mano: un documento o evento que pudo llegar al SIFEN conserva su duda.
  También vale para el endpoint raw deprecado de eventos
  (`POST /v1/emitters/{emitter_id}/events`, sólo administradores): un evento
  ligado a un documento que nunca se firmó se rechaza al prepararse
  (`qr_present: false`), cuando antes se enviaba, porque un evento actúa
  sobre el CDC de un DE firmado.
- El KuDE imprime el ambiente que registró el documento y rechaza uno
  desconocido con la misma regla que todo lo demás
  (`422 sifen.environment_unknown`), en lugar de rotularlo como producción.
- El nombre del emisor de un DE de producción no puede ser el literal de
  pruebas del MT (1263): lo rechaza el builder al armarlo
  (`documents.emisor.test_name_in_production`). Como el QR ya delata el
  ambiente en el que se firmó, no se repite al enviar.

## Dónde se hace cumplir

| Regla | Dónde |
|-------|-------|
| Conjunto permitido | `domain/emitters/environments.py` `allowed_tax_environments`; lo usan `EmitterService`, `DocumentService`, `EventService`, `NumberingSeriesService`, `KilaSifenEmissionEngine`, `KilaSifenEventGateway`, `KilaSifenQueryGateway` y el worker de documentos |
| Alta de documentos, eventos y numeración | `DocumentService._create_document` (después del reintento idempotente), `EventService._resolve_emitter_for_new_event`, `NumberingSeriesService.set_last_number` |
| Alta y cambio de emisor | `application/emitters/service.py` `EmitterService.create_emitter` y `update_emitter` (`emitters.tax_environment_mismatch`) |
| Ambiente fijo después de emitir | `EmitterService.update_emitter`; `infrastructure/db/repositories/emitters.py` `has_issued` |
| Ruteo explícito y servidor | `infrastructure/sifen/routing.py` `sifen_route`, `allowed_route`, `record_route` y `SifenRoute.endpoint` |
| Recepción de DE | `infrastructure/sifen/engine.py` `KilaSifenEmissionEngine.prepare_document` y `submit_prepared`, `KilaSifenDocumentTransport.submit` |
| Consulta de DE y de RUC | `infrastructure/sifen/query.py` `KilaSifenQueryGateway._run_consulta`; `application/queries/service.py` `QueryService.query_document` (documento contra emisor) |
| Eventos | `infrastructure/sifen/event.py` `KilaSifenEventGateway.prepare_event` y `submit_prepared`; `application/events/service.py` `begin_queued_event_attempt` y `_submit_inline`; `application/events/attempts.py` |
| Registro del documento y del evento | `application/documents/service.py` `_create_document`; `application/events/service.py` `_create_and_submit_event`; `infrastructure/db/repositories/sifen_environment.py`; migración `20261129_18` |
| Control del worker antes de enviar | `infrastructure/jobs/workers.py` `_claim_document_attempt` (documento, emisor, servidor, QR y directiva del sandbox); `infrastructure/jobs/document_attempts.py` `EnvironmentRefused` |
| Sandbox | `application/sandbox/service.py` `SandboxOutcomePolicy.apply` y `resolve`; `infrastructure/sandbox/transport.py` e `infrastructure/sandbox/query.py` |
| QR del XML firmado | `infrastructure/sifen/routing.py` `SifenRoute.require_signed_for_this_environment` (la única implementación), llamado desde `_claim_document_attempt` (preparación, reenvío y conciliación), `QueryService.query_document`, `EventService._require_recorded_environments` y `attempts.py` `_require_signed_document` (envío y consulta de `xContEv`) |
| KuDE | `infrastructure/kude/data_extractor.py` `_kude_environment` |

## Cómo pasa una instalación a producción

Lo decide y lo hace quien opera la instalación; ningún endpoint lo cambia.
Las tres variables cambian juntas, o la API no arranca:

```
KILA_SIFEN_ENVIRONMENT=production
KILA_SIFEN_SIFEN_ENVIRONMENT=production
KILA_SIFEN_ENABLE_PRODUCTION=true
```

`environment=production` exige además lo que ya exigía `staging`: claves de
arranque, `KILA_SIFEN_ENCRYPTION_KEY` válida, PostgreSQL y Redis que no sean
`localhost` y límites de pedidos activos. Se reinician la API, el worker y el
outbox con la misma configuración.

Después del cambio:

- Los emisores existentes conservan su ambiente. Un emisor `test` sigue
  emitiendo, consultando y enviando eventos contra `sifen-test`, igual que
  antes; si ya emitió, su ambiente no se puede cambiar.
- Los documentos y eventos existentes conservan el ambiente que registraron
  (el de su emisor) y sus reintentos siguen yendo al mismo servidor.
- Un emisor real se da de alta nuevo, con `tax_environment=production`, su
  certificado y su timbrado reales.

Volver de `production` a `test` deja a los emisores de producción fuera del
conjunto permitido: sus documentos, eventos y declaraciones de numeración
nuevos se rechazan al crearse, y sus envíos y consultas antes de la red
(`sifen.environment_not_allowed`), sin perder datos.

## Consecuencias

- Una instalación puede tener emisores de los dos ambientes en el mismo
  proceso; cada pedido sale al servidor de su emisor.
- RUC + DV siguen siendo únicos en la plataforma (ADR-0003). Un RUC que ya
  emitió como emisor `test` no puede tener, en la misma instalación, un emisor
  de producción nuevo, y su ambiente tampoco se puede cambiar: ese
  contribuyente necesita otra instalación para facturar de verdad, o un
  cambio de la unicidad que este ADR no hace.
- Cambian contratos visibles: `details.allowed` de
  `emitters.tax_environment_mismatch` pasa a ser una lista; aparecen
  `emitters.tax_environment_locked`, `sifen.environment_unknown`,
  `sifen.environment_not_allowed`, `sifen.environment_mismatch`,
  `sifen.environment_host_mismatch`, `sifen.environment_qr_mismatch` y
  `sandbox.test_emitter_required`, que reemplaza a
  `sandbox.test_runtime_required`; documentos y eventos exponen
  `sifen_environment`, también en el `data` de sus webhooks, para que quien
  los recibe distinga un documento de prueba de uno de producción sin otra
  llamada. `GET` de un emisor sigue devolviendo `tax_environment`.
  Los gateways rechazan con `TaxEnvironmentError`
  (`domain/emitters/environments.py`, un `422`) en lugar de
  `SifenValidationError`.
- Un documento o evento cuyo registro no coincide con su emisor no se envía
  nunca: hay que corregir los datos a mano y reintentar el job.
