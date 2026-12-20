import type {
  ActivityRow,
  AnnotationRow,
  AuditEventRow,
  CaseRecord,
  CrossCaseSignal,
  Entities,
  FinancialSummary,
  ComplaintRow,
  CopilotAnswer,
  FindingRow,
  GraphPayload,
  IndicatorHit,
  IngestionIssue,
  IngestionJob,
  StatementRow,
  InvestigationSummary,
  ObservationList,
  ProblemBody,
  RelationshipRow,
  SessionBody,
  SourceRecord,
  TraceResult,
  TransactionRow,
  UserRow,
  WalkResult,
} from "./types";

export const SESSION_EXPIRED_EVENT = "vagexa:session-expired";

let csrfToken: string | null = null;

function rememberSession(body: SessionBody) {
  csrfToken = body.csrf_token;
}

export class ApiError extends Error {
  status: number;
  body: ProblemBody;

  constructor(status: number, body: ProblemBody) {
    super(body.detail || body.title);
    this.status = status;
    this.body = body;
  }
}

export function errorText(err: unknown, fallback: string): string {
  if (err instanceof ApiError) {
    return err.body.detail || err.body.title || fallback;
  }
  return fallback;
}

async function fail(response: Response, path: string): Promise<never> {
  let body: ProblemBody;
  try {
    body = (await response.json()) as ProblemBody;
  } catch {
    body = {
      type: "about:blank",
      title: "Request failed",
      status: response.status,
      detail: `The server answered ${response.status}.`,
    };
  }
  if (response.status === 401 && !path.startsWith("/api/v1/auth/")) {
    csrfToken = null;
    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  }
  throw new ApiError(response.status, body);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    credentials: "include",
    headers: {
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...(csrfToken && init?.method && init.method !== "GET" ? { "X-CSRF-Token": csrfToken } : {}),
      ...init?.headers,
    },
  });
  if (!response.ok) {
    return fail(response, path);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

async function upload<T>(path: string, body: FormData): Promise<T> {
  const response = await fetch(path, {
    method: "POST",
    credentials: "include",
    headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
    body,
  });
  if (!response.ok) {
    return fail(response, path);
  }
  return (await response.json()) as T;
}

const caseRoot = (caseId: string) => `/api/v1/cases/${caseId}`;

export const api = {
  healthLive: () => request<{ status: string; version: string }>("/health/live"),
  healthReady: () => request<{ status: string; version: string }>("/health/ready"),
  me: async () => {
    const body = await request<SessionBody>("/api/v1/auth/me");
    rememberSession(body);
    return body;
  },
  login: async (username: string, password: string) => {
    const body = await request<SessionBody>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    rememberSession(body);
    return body;
  },
  changePassword: async (currentPassword: string, newPassword: string) => {
    const body = await request<{ status: string; csrf_token: string }>("/api/v1/auth/password", {
      method: "POST",
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
    csrfToken = body.csrf_token;
    return body;
  },
  logout: () => request<void>("/api/v1/auth/logout", { method: "POST" }),
  cases: () => request<{ items: CaseRecord[]; next_cursor: string | null }>("/api/v1/cases"),
  case: (id: string) => request<CaseRecord>(caseRoot(id)),
  createCase: (input: { reference: string; title: string; opened_on: string }) =>
    request<CaseRecord>("/api/v1/cases", {
      method: "POST",
      body: JSON.stringify({ ...input, data_classification: "synthetic" }),
    }),
  summary: (caseId: string) => request<InvestigationSummary>(`${caseRoot(caseId)}/summary`),
  entities: (caseId: string) => request<Entities>(`${caseRoot(caseId)}/entities`),
  auditEvents: (caseId: string, cursor?: string | null) =>
    request<{ items: AuditEventRow[]; next_cursor: string | null }>(
      `${caseRoot(caseId)}/audit-events${cursor ? `?cursor=${cursor}` : ""}`,
    ),
  evidenceList: (caseId: string, query = "") =>
    request<{
      items: {
        id: string;
        kind: string;
        object_id: string;
        content_hash: string;
        provenance_id: string;
        supersedes_id: string | null;
        created_at: string;
      }[];
      next_cursor: string | null;
    }>(`${caseRoot(caseId)}/evidence${query}`),
  supersedeEvidence: (caseId: string, evidenceId: string, reason: string) =>
    request<{ id: string; supersedes_id: string; content_hash: string }>(
      `${caseRoot(caseId)}/evidence/${evidenceId}/supersede`,
      { method: "POST", body: JSON.stringify({ reason }) },
    ),
  updateTitle: (caseId: string, title: string) =>
    request<CaseRecord>(`${caseRoot(caseId)}/title`, {
      method: "POST",
      body: JSON.stringify({ title }),
    }),
  evidence: (caseId: string, kind: string, objectId: string) =>
    request<SourceRecord>(`${caseRoot(caseId)}/evidence/${kind}/${objectId}`),
  relationshipEvidence: (relationshipId: string) =>
    request<{ relationship_id: string; analytical_note: string; items: SourceRecord[] }>(
      `/api/v1/relationships/${relationshipId}/evidence`,
    ),
  gatewayRecords: (caseId: string) =>
    request<{ items: SourceRecord[] }>(`${caseRoot(caseId)}/gateway-records`),
  addGatewayRecord: (caseId: string, body: Record<string, string>) =>
    request<SourceRecord>(`${caseRoot(caseId)}/gateway-records`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  uploadDataset: (
    caseId: string,
    file: File,
    subjectAccount: string,
    subjectIfsc: string,
    subjectVpa = "",
  ) => {
    const body = new FormData();
    body.set("file", file);
    if (subjectAccount) body.set("subject_account", subjectAccount);
    if (subjectIfsc) body.set("subject_ifsc", subjectIfsc);
    if (subjectVpa) body.set("subject_vpa", subjectVpa);
    return upload<IngestionJob>(`${caseRoot(caseId)}/statements`, body);
  },
  job: (jobId: string) => request<IngestionJob>(`/api/v1/jobs/${jobId}`),
  jobIssues: (jobId: string) =>
    request<{ items: IngestionIssue[] }>(`/api/v1/jobs/${jobId}/issues`),
  statements: (caseId: string) =>
    request<{ items: StatementRow[] }>(`${caseRoot(caseId)}/statements`),
  reprocessStatement: (statementId: string) =>
    request<IngestionJob>(`/api/v1/statements/${statementId}/reprocess`, { method: "POST" }),
  caseAccounts: (caseId: string) =>
    request<{
      items: {
        id: string;
        kind: string;
        masked: string | null;
        observations: {
          id: string;
          holder_name_raw: string | null;
          bank_name_raw: string | null;
          statement_id: string | null;
        }[];
      }[];
    }>(`${caseRoot(caseId)}/accounts`),
  downloadStatementSource: async (statementId: string) => {
    const response = await fetch(`/api/v1/statements/${statementId}/source`, {
      credentials: "include",
    });
    if (!response.ok) return fail(response, `/api/v1/statements/${statementId}/source`);
    return response.blob();
  },
  transactions: (caseId: string, query = "") =>
    request<{ items: TransactionRow[]; next_cursor: string | null }>(
      `${caseRoot(caseId)}/transactions${query}`,
    ),
  financialSummary: (caseId: string) =>
    request<FinancialSummary>(`${caseRoot(caseId)}/financial-summary`),
  activity: (caseId: string) =>
    request<{ items: ActivityRow[]; comparison: string }>(`${caseRoot(caseId)}/activity`),
  getTrace: (traceId: string) => request<TraceResult>(`/api/v1/traces/${traceId}`),
  trace: (
    caseId: string,
    seedIds: string[],
    maxLayer: number,
    seedComplaints?: { transaction_id: string; complaint_id: string }[],
  ) =>
    request<TraceResult>(`${caseRoot(caseId)}/traces`, {
      method: "POST",
      body: JSON.stringify({
        seed_transaction_ids: seedIds,
        policy: "fifo",
        policy_version: "fifo.v1",
        max_layer: maxLayer,
        currency: "INR",
        seed_complaints: seedComplaints ?? [],
      }),
    }),
  listIndicators: (caseId: string) =>
    request<{ items: IndicatorHit[]; run_id: string | null; parameters?: Record<string, unknown> }>(
      `${caseRoot(caseId)}/indicators`,
    ),
  indicators: (
    caseId: string,
    windowStart: string,
    windowEnd: string,
    thresholds?: {
      fan_in_min: number;
      fan_out_min: number;
      pass_through_ratio: string;
      pass_through_dwell_hours: string;
      amount_floor: string;
    },
  ) =>
    request<{ items: IndicatorHit[] }>(`${caseRoot(caseId)}/indicator-runs`, {
      method: "POST",
      body: JSON.stringify({
        window_start: windowStart,
        window_end: windowEnd,
        currency: "INR",
        ...(thresholds ?? {}),
      }),
    }),
  findings: (caseId: string, query = "") =>
    request<{ items: FindingRow[]; next_cursor: string | null }>(
      `${caseRoot(caseId)}/findings${query}`,
    ),
  walk: (caseId: string, accountId: string, direction: string) =>
    request<WalkResult>(`${caseRoot(caseId)}/statement-walks`, {
      method: "POST",
      body: JSON.stringify({
        start_account_id: accountId,
        direction,
        max_layer: 3,
        currency: "INR",
        window_start: "2026-01-01",
        window_end: "2026-12-31",
      }),
    }),
  graph: (caseId: string, query: string) =>
    request<GraphPayload>(`${caseRoot(caseId)}/graph${query}`),
  crossCaseSignals: (caseId: string) =>
    request<{ items: CrossCaseSignal[] }>(`${caseRoot(caseId)}/cross-case-signals`),
  observations: (caseId: string) => request<ObservationList>(`${caseRoot(caseId)}/observations`),
  addObservation: (caseId: string, body: Record<string, string>) =>
    request<{ id: string; kind: string }>(`${caseRoot(caseId)}/observations`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  importObservations: (caseId: string, file: File) => {
    const body = new FormData();
    body.set("file", file);
    return upload<{ inserted: number; errors: { line_number: number; message: string }[] }>(
      `${caseRoot(caseId)}/observations/import`,
      body,
    );
  },
  requestLookup: (caseId: string, domain: string) =>
    request<void>(`${caseRoot(caseId)}/observations/dns`, {
      method: "POST",
      body: JSON.stringify({ domain }),
    }),
  relationships: (caseId: string, query = "") =>
    request<{ items: RelationshipRow[]; next_cursor: string | null }>(
      `${caseRoot(caseId)}/relationships${query}`,
    ),
  correlate: (caseId: string) =>
    request<{ inserted: number; already_present: number; items: RelationshipRow[] }>(
      `${caseRoot(caseId)}/correlations`,
      { method: "POST" },
    ),
  reviewRelationship: (id: string, decision: "confirm" | "reject", note: string) =>
    request<RelationshipRow>(`/api/v1/relationships/${id}/${decision}`, {
      method: "POST",
      body: JSON.stringify({ note }),
    }),
  complaints: (caseId: string) =>
    request<{ items: ComplaintRow[] }>(`${caseRoot(caseId)}/complaints`),
  seedCandidates: (caseId: string) =>
    request<{
      items: {
        complaint_id: string;
        external_reference: string;
        transaction_id: string;
        amount: string;
        currency: string;
        booking_date: string;
        assertion_kind: string;
        limitation: string;
        confirmed?: boolean;
      }[];
      limitation: string;
    }>(`${caseRoot(caseId)}/seed-candidates`),
  confirmSeed: (caseId: string, complaintId: string, transactionId: string) =>
    request<{ id: string; complaint_id: string; transaction_id: string }>(
      `${caseRoot(caseId)}/complaint-seeds`,
      {
        method: "POST",
        body: JSON.stringify({ complaint_id: complaintId, transaction_id: transactionId }),
      },
    ),
  addComplaint: (
    caseId: string,
    body: {
      external_reference: string;
      narrative: string;
      reported_at?: string;
      amount?: string;
      currency?: string;
    },
  ) =>
    request<ComplaintRow>(`${caseRoot(caseId)}/complaints`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  askCopilot: (caseId: string, tool: string, question: string, evidenceIds: string[] = []) =>
    request<CopilotAnswer>(`${caseRoot(caseId)}/copilot/queries`, {
      method: "POST",
      body: JSON.stringify({
        tool,
        question: question || null,
        mode: "deterministic",
        evidence_ids: evidenceIds,
      }),
    }),
  copilotHistory: (caseId: string) =>
    request<{ items: { id: string; tools: string[]; created_at: string }[] }>(
      `${caseRoot(caseId)}/copilot/queries`,
    ),
  reviewFinding: (findingId: string, decision: "investigate_further" | "dismiss", note: string) =>
    request<{ id: string }>(`/api/v1/findings/${findingId}/review`, {
      method: "POST",
      body: JSON.stringify({ decision, note }),
    }),
  users: () => request<{ items: UserRow[] }>("/api/v1/users"),
  createUser: (body: {
    username: string;
    display_name: string;
    password: string;
    roles: string[];
  }) =>
    request<UserRow>("/api/v1/users", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  setUserStatus: (userId: string, status: "active" | "disabled") =>
    request<{ status: string }>(`/api/v1/users/${userId}/status`, {
      method: "POST",
      body: JSON.stringify({ status }),
    }),
  assignCase: (caseId: string, userId: string, caseRole: string) =>
    request<{ status: string }>(`${caseRoot(caseId)}/assignments`, {
      method: "POST",
      body: JSON.stringify({ user_id: userId, case_role: caseRole }),
    }),
  closeCase: (caseId: string) =>
    request<CaseRecord>(`${caseRoot(caseId)}/close`, { method: "POST" }),
  annotations: (caseId: string) =>
    request<{ items: AnnotationRow[] }>(`${caseRoot(caseId)}/annotations`),
  addAnnotation: (caseId: string, body: { target_kind: string; target_id: string; body: string }) =>
    request<AnnotationRow>(`${caseRoot(caseId)}/annotations`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  lookupDns: (caseId: string, domain: string) =>
    request<{ inserted: number }>(`${caseRoot(caseId)}/observations/dns`, {
      method: "POST",
      body: JSON.stringify({ domain }),
    }),
  lookupRdap: (caseId: string, domain: string) =>
    request<{ id: string }>(`${caseRoot(caseId)}/observations/rdap`, {
      method: "POST",
      body: JSON.stringify({ domain }),
    }),
  lookupCertificates: (caseId: string, domain: string) =>
    request<{ inserted: number }>(`${caseRoot(caseId)}/observations/certificates`, {
      method: "POST",
      body: JSON.stringify({ domain }),
    }),
  lookupAsn: (caseId: string, ip: string) =>
    request<{ id?: string; inserted?: number }>(`${caseRoot(caseId)}/observations/asn`, {
      method: "POST",
      body: JSON.stringify({ ip }),
    }),
  downloadReport: async (caseId: string) => {
    const response = await fetch(`${caseRoot(caseId)}/reports`, {
      method: "POST",
      credentials: "include",
      headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
    });
    if (!response.ok) return fail(response, `${caseRoot(caseId)}/reports`);
    return response.text();
  },
  downloadCsv: async (caseId: string) => {
    const response = await fetch(`${caseRoot(caseId)}/transactions.csv`, {
      credentials: "include",
    });
    if (!response.ok) return fail(response, `${caseRoot(caseId)}/transactions.csv`);
    return response.text();
  },
};
