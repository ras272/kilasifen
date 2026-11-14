import { HttpClient } from "./http";
import type {
  CancelDocumentInput,
  CreateOptions,
  CreatedDocument,
  CreatedEvent,
  CreatedInutilization,
  DocumentList,
  DocumentListOptions,
  DocumentWithJob,
  EventWithJob,
  FacturaCreateInput,
  InutilizeNumbersInput,
  Job,
  KilaResponse,
  NominateDocumentInput,
  NotaCreditoCreateInput,
  NotaDebitoCreateInput,
  ReconciledDocument,
  RequestOptions,
  RucQuery,
  SandboxOutcome,
  WebhookDelivery,
  WebhookEndpoint,
  WebhookEndpointCreateInput,
  WebhookEndpointUpdateInput,
  WebhookReplayInput,
} from "./types";

export class FacturasResource {
  constructor(private readonly http: HttpClient) {}

  create(
    emitterId: string,
    input: FacturaCreateInput,
    options: CreateOptions,
  ): Promise<KilaResponse<CreatedDocument>> {
    return createDocument(
      this.http,
      `/v1/emitters/${segment(emitterId, "emitterId")}/documents/facturas`,
      input,
      options,
    );
  }
}

export class NotasCreditoResource {
  constructor(private readonly http: HttpClient) {}

  create(
    emitterId: string,
    input: NotaCreditoCreateInput,
    options: CreateOptions,
  ): Promise<KilaResponse<CreatedDocument>> {
    return createDocument(
      this.http,
      `/v1/emitters/${segment(emitterId, "emitterId")}/documents/notas-credito`,
      input,
      options,
    );
  }
}

export class NotasDebitoResource {
  constructor(private readonly http: HttpClient) {}

  create(
    emitterId: string,
    input: NotaDebitoCreateInput,
    options: CreateOptions,
  ): Promise<KilaResponse<CreatedDocument>> {
    return createDocument(
      this.http,
      `/v1/emitters/${segment(emitterId, "emitterId")}/documents/notas-debito`,
      input,
      options,
    );
  }
}

export class DocumentsResource {
  constructor(private readonly http: HttpClient) {}

  get(
    emitterId: string,
    documentId: string,
    options: RequestOptions = {},
  ): Promise<KilaResponse<DocumentWithJob>> {
    return this.http.json<DocumentWithJob>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/documents/${segment(documentId, "documentId")}`,
      requestFields(options),
    );
  }

  list(
    emitterId: string,
    options: DocumentListOptions = {},
  ): Promise<KilaResponse<DocumentList>> {
    const query = queryString({
      limit: options.limit,
      offset: options.offset,
      internal_status: options.internalStatus,
      document_type: options.documentType,
      external_id: options.externalId,
      cdc: options.cdc,
    });
    return this.http.json<DocumentList>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/documents${query}`,
      requestFields(options),
    );
  }

  query(
    emitterId: string,
    documentId: string,
    options: RequestOptions = {},
  ): Promise<KilaResponse<ReconciledDocument>> {
    return this.http.json<ReconciledDocument>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/queries/documents/${segment(documentId, "documentId")}`,
      requestFields(options),
    );
  }

  /**
   * Resolve an uncertain document by querying SIFEN with its existing CDC.
   * The call itself never transmits the DE; when SIFEN answers 0420 a pending
   * document goes back to the queue and the worker resends the same signed
   * DE (same CDC).
   */
  reconcile(
    emitterId: string,
    documentId: string,
    options: RequestOptions = {},
  ): Promise<KilaResponse<ReconciledDocument>> {
    return this.http.json<ReconciledDocument>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/queries/documents/${segment(documentId, "documentId")}/reconcile`,
      { method: "POST", ...requestFields(options) },
    );
  }
}

export class QueriesResource {
  constructor(private readonly http: HttpClient) {}

  ruc(
    emitterId: string,
    ruc: string,
    options: RequestOptions = {},
  ): Promise<KilaResponse<{ ruc_query: RucQuery }>> {
    return this.http.json<{ ruc_query: RucQuery }>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/queries/ruc/${segment(ruc, "ruc")}`,
      requestFields(options),
    );
  }
}

export class EventsResource {
  constructor(private readonly http: HttpClient) {}

  cancel(
    emitterId: string,
    documentId: string,
    input: CancelDocumentInput,
    options: RequestOptions = {},
  ): Promise<KilaResponse<CreatedEvent>> {
    return this.http.json<CreatedEvent>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/documents/${segment(documentId, "documentId")}/cancel`,
      { method: "POST", body: input, ...requestFields(options) },
    );
  }

  nominate(
    emitterId: string,
    documentId: string,
    input: NominateDocumentInput,
    options: RequestOptions = {},
  ): Promise<KilaResponse<CreatedEvent>> {
    return this.http.json<CreatedEvent>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/documents/${segment(documentId, "documentId")}/nominate`,
      { method: "POST", body: input, ...requestFields(options) },
    );
  }

  inutilize(
    emitterId: string,
    input: InutilizeNumbersInput,
    options: RequestOptions = {},
  ): Promise<KilaResponse<CreatedInutilization>> {
    return this.http.json<CreatedInutilization>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/inutilizations`,
      { method: "POST", body: input, ...requestFields(options) },
    );
  }

  get(
    emitterId: string,
    eventId: string,
    options: RequestOptions = {},
  ): Promise<KilaResponse<EventWithJob>> {
    return this.http.json<EventWithJob>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/events/${segment(eventId, "eventId")}`,
      requestFields(options),
    );
  }
}

export class WebhooksResource {
  constructor(private readonly http: HttpClient) {}

  create(
    emitterId: string,
    input: WebhookEndpointCreateInput,
    options: RequestOptions = {},
  ): Promise<KilaResponse<{ webhook_endpoint: WebhookEndpoint }>> {
    return this.http.json<{ webhook_endpoint: WebhookEndpoint }>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/webhooks`,
      { method: "POST", body: input, ...requestFields(options) },
    );
  }

  list(
    emitterId: string,
    options: RequestOptions = {},
  ): Promise<KilaResponse<{ webhook_endpoints: WebhookEndpoint[] }>> {
    return this.http.json<{ webhook_endpoints: WebhookEndpoint[] }>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/webhooks`,
      requestFields(options),
    );
  }

  update(
    emitterId: string,
    endpointId: string,
    input: WebhookEndpointUpdateInput,
    options: RequestOptions = {},
  ): Promise<KilaResponse<{ webhook_endpoint: WebhookEndpoint }>> {
    if (Object.keys(input).length === 0) {
      throw new TypeError("webhook update must contain at least one field");
    }
    return this.http.json<{ webhook_endpoint: WebhookEndpoint }>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/webhooks/${segment(endpointId, "endpointId")}`,
      { method: "PATCH", body: input, ...requestFields(options) },
    );
  }

  replay(
    emitterId: string,
    endpointId: string,
    input: WebhookReplayInput,
    options: RequestOptions = {},
  ): Promise<KilaResponse<{ delivery: WebhookDelivery; job: Job }>> {
    return this.http.json<{ delivery: WebhookDelivery; job: Job }>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/webhooks/${segment(endpointId, "endpointId")}/deliveries/replay`,
      { method: "POST", body: input, ...requestFields(options) },
    );
  }

  /** Sends a signed synthetic `webhook.test` event to verify an endpoint. */
  sendTestEvent(
    emitterId: string,
    endpointId: string,
    options: RequestOptions = {},
  ): Promise<KilaResponse<{ delivery: WebhookDelivery; job: Job }>> {
    return this.http.json<{ delivery: WebhookDelivery; job: Job }>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/webhooks/${segment(endpointId, "endpointId")}/test`,
      { method: "POST", ...requestFields(options) },
    );
  }

  getDelivery(
    emitterId: string,
    deliveryId: string,
    options: RequestOptions = {},
  ): Promise<KilaResponse<{ delivery: WebhookDelivery; job: Job | null }>> {
    return this.http.json<{ delivery: WebhookDelivery; job: Job | null }>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/webhook-deliveries/${segment(deliveryId, "deliveryId")}`,
      requestFields(options),
    );
  }
}

export class JobsResource {
  constructor(private readonly http: HttpClient) {}

  get(
    emitterId: string,
    jobId: string,
    options: RequestOptions = {},
  ): Promise<KilaResponse<{ job: Job }>> {
    return this.http.json<{ job: Job }>(
      `/v1/emitters/${segment(emitterId, "emitterId")}/jobs/${segment(jobId, "jobId")}`,
      requestFields(options),
    );
  }
}

function requestFields(options: RequestOptions): RequestOptions {
  return {
    ...(options.signal ? { signal: options.signal } : {}),
    ...(options.timeoutMs === undefined ? {} : { timeoutMs: options.timeoutMs }),
    ...(options.headers ? { headers: options.headers } : {}),
  };
}

/** Server limit of `idempotency_key`. */
const MAX_IDEMPOTENCY_KEY_LENGTH = 128;

function createDocument(
  http: HttpClient,
  path: string,
  input: FacturaCreateInput | NotaCreditoCreateInput | NotaDebitoCreateInput,
  options: CreateOptions,
): Promise<KilaResponse<CreatedDocument>> {
  const idempotencyKey = requireIdempotencyKey(options);
  return http.json<CreatedDocument>(path, {
    method: "POST",
    body: { ...input, idempotency_key: idempotencyKey },
    idempotencyKey,
    ...createRequestFields(options),
  });
}

/**
 * The type already requires the key; this guards JavaScript callers. A create
 * without it cannot be retried safely: the API would emit a second document.
 */
function requireIdempotencyKey(options: CreateOptions | undefined): string {
  const key: unknown = options?.idempotencyKey;
  if (typeof key !== "string" || !key.trim()) {
    throw new TypeError(
      "idempotencyKey is required: a retry without it could emit a second fiscal document",
    );
  }
  if (key.length > MAX_IDEMPOTENCY_KEY_LENGTH) {
    throw new TypeError(
      `idempotencyKey must have at most ${MAX_IDEMPOTENCY_KEY_LENGTH} characters`,
    );
  }
  return key;
}

function createRequestFields(options: CreateOptions): RequestOptions {
  const headers = { ...options.headers };
  const reservedHeader = Object.keys(headers).find(
    (name) => name.toLowerCase() === "x-kila-test-outcome",
  );
  if (reservedHeader) {
    throw new TypeError(
      "Use sandboxOutcome instead of setting X-Kila-Test-Outcome directly",
    );
  }
  if (options.sandboxOutcome !== undefined) {
    if (!isSandboxOutcome(options.sandboxOutcome)) {
      throw new TypeError(
        `sandboxOutcome must be one of: ${SANDBOX_OUTCOMES.join(", ")}`,
      );
    }
    headers["X-Kila-Test-Outcome"] = options.sandboxOutcome;
  }
  return {
    ...(options.signal ? { signal: options.signal } : {}),
    ...(options.timeoutMs === undefined ? {} : { timeoutMs: options.timeoutMs }),
    ...(Object.keys(headers).length > 0 ? { headers } : {}),
  };
}

const SANDBOX_OUTCOMES: readonly SandboxOutcome[] = [
  "approved",
  "approved_with_observation",
  "rejected",
  "transport_timeout",
  "accepted_but_response_lost",
];

function isSandboxOutcome(value: string): value is SandboxOutcome {
  return (SANDBOX_OUTCOMES as readonly string[]).includes(value);
}

function segment(value: string, name: string): string {
  if (!value.trim()) throw new TypeError(`${name} must not be empty`);
  return encodeURIComponent(value);
}

function queryString(
  values: Record<string, string | number | undefined>,
): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined) params.set(key, String(value));
  }
  const serialized = params.toString();
  return serialized ? `?${serialized}` : "";
}
