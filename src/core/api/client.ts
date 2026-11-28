/**
 * Typed client for the SBDMA FastAPI backend.
 *
 * Rules encoded here:
 *  - the session lives in httpOnly cookies, so every request sends
 *    `credentials: 'include'` and no token ever touches JavaScript;
 *  - a 401 triggers exactly one refresh attempt, then the caller decides;
 *  - the server's unified envelope ({success, data, meta, errors}) is unwrapped
 *    into either a value or an ApiError that keeps both Arabic and English text;
 *  - downloads go through the same auth path (a bare <a href> would not carry
 *    the cookie on cross-origin setups and would bypass error handling).
 */

import type { Branding } from '@/core/branding';
import type {
  Instrument,
  LimitSource,
  ReferenceEquipment,
  ReferenceStandard,
  RunRecord,
  RunTestResult,
  Status,
  UserAccount,
} from '@/core/types';

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL ?? '/api/v1';

export interface ApiErrorBody {
  code: string;
  field: string | null;
  message_ar: string;
  message_en: string;
  details?: Record<string, unknown>;
}

export class ApiError extends Error {
  readonly code: string;
  readonly field: string | null;
  readonly messageAr: string;
  readonly status: number;
  readonly details: Record<string, unknown>;

  constructor(status: number, body: ApiErrorBody) {
    super(body.message_en);
    this.name = 'ApiError';
    this.status = status;
    this.code = body.code;
    this.field = body.field ?? null;
    this.messageAr = body.message_ar;
    this.details = body.details ?? {};
  }

  /** Localized message for a toast or inline error. */
  text(lang: 'ar' | 'en'): string {
    // `super.message` would read Error.prototype.message (always ""), so the
    // English text must come from the instance.
    return lang === 'ar' ? this.messageAr || this.message : this.message || this.messageAr;
  }
}

/** Thrown when the API is unreachable — the caller falls back to cached data. */
export class OfflineError extends Error {
  constructor(cause?: unknown) {
    super('api-unreachable');
    this.name = 'OfflineError';
    this.cause = cause;
  }
}

interface Envelope<T> {
  success: boolean;
  data: T | null;
  meta: Record<string, unknown> | null;
  errors: ApiErrorBody[];
}

let refreshInFlight: Promise<boolean> | null = null;

async function refreshSession(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = (async () => {
      try {
        const response = await fetch(`${API_BASE}/auth/refresh`, {
          method: 'POST',
          credentials: 'include',
          headers: { Accept: 'application/json' },
        });
        return response.ok;
      } catch {
        return false;
      } finally {
        // allow a later 401 to try again
        setTimeout(() => {
          refreshInFlight = null;
        }, 0);
      }
    })();
  }
  return refreshInFlight;
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  retryOnUnauthorized = true,
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      credentials: 'include',
      headers: {
        Accept: 'application/json',
        // FormData must keep the browser-generated multipart boundary; only
        // string/JSON bodies get the JSON content type set here.
        ...(init.body && !(init.body instanceof FormData)
          ? { 'Content-Type': 'application/json' }
          : {}),
        ...(init.headers ?? {}),
      },
    });
  } catch (error) {
    throw new OfflineError(error);
  }

  if (response.status === 401 && retryOnUnauthorized && !path.startsWith('/auth/login')) {
    const refreshed = await refreshSession();
    if (refreshed) return request<T>(path, init, false);
  }

  let body: Envelope<T> | null = null;
  try {
    body = (await response.json()) as Envelope<T>;
  } catch {
    body = null;
  }

  if (!response.ok || !body?.success) {
    const first = body?.errors?.[0];
    throw new ApiError(
      response.status,
      first ?? {
        code: 'HTTP_ERROR',
        field: null,
        message_ar: `فشل الطلب (${response.status})`,
        message_en: `Request failed (${response.status})`,
      },
    );
  }
  return body.data as T;
}

// ─────────────────────────────── DTO shapes ──────────────────────────────── //

export interface ServerUser {
  id: string;
  username: string;
  email?: string;
  full_name_ar: string;
  full_name_en: string;
  roles: string[];
  permissions: string[];
  department_id: string | null;
  department_code?: string | null;
  must_change_password?: boolean;
}

export interface ServerInstrument {
  id: string;
  department_id: string;
  asset_code: string;
  category: string;
  manufacturer: string;
  model: string;
  part_number: string | null;
  serial_number: string;
  software_version: string | null;
  calibration_freq_days: number;
  last_calibration_date: string | null;
  next_due_date: string | null;
  status: 'ACTIVE' | 'OUT_OF_SERVICE' | 'UNDER_MAINTENANCE';
  d2_lamp_hours: number;
  /** the gallery tile — "HPLC (2)" and the number in the red circle */
  label_ar?: string | null;
  label_en?: string | null;
  device_number?: number | null;
}

/** One tested field of a protocol test, as stored in the approved protocol. */
export interface ServerTestField {
  key: string;
  label_ar: string;
  label_en: string;
  type: 'number' | 'integer' | 'series' | 'text' | 'select' | 'boolean' | 'spectrum';
  unit?: string | null;
  length?: number | null;
  options?: string[] | null;
  required?: boolean;
  hint_ar?: string | null;
}

/** A limit stored against a test, with the source it came from. */
export interface ServerAcceptanceLimit {
  id: string;
  metric_key: string;
  source_type: string;
  operator: string;
  min_value: string | null;
  max_value: string | null;
  unit: string;
  approval_status: string;
}

/** GET /tests/{code}/definition — the page renders itself from this answer. */
export interface ServerTestDefinition {
  test_code: string;
  name_ar: string;
  name_en: string;
  module: string;
  standard_ref: string;
  is_active: boolean;
  protocol_code: string;
  protocol_version: string;
  limit_source_policy: string;
  fields: ServerTestField[];
  formulas: Array<{
    key: string;
    expression: string;
    description_ar: string;
    description_en: string;
    decimals: number;
  }>;
  metrics: string[];
  chart: string;
  procedure_en: string[];
  procedure_ar: string[];
  limits: ServerAcceptanceLimit[];
  resolved_limits: Record<string, ServerAcceptanceLimit>;
}

/** One metric as the server judged it. */
export interface ServerEvaluatedMetric {
  metric_key: string;
  value: string | null;
  unit: string;
  applied_limit_id: string | null;
  applied_source: string | null;
  comparator: string;
  limit_text: string;
  status: Status;
  message_ar: string | null;
}

export interface ServerSeriesStatistics {
  n: number;
  mean: string | null;
  sd: string | null;
  rsd_pct: string | null;
  min: string;
  max: string;
  deviation: string | null;
}

/** POST /tests/{code}/evaluate — the server's own recomputation, nothing stored. */
export interface ServerTestEvaluation {
  test_code: string;
  status: Status;
  outputs: Record<string, unknown>;
  metrics: ServerEvaluatedMetric[];
  notes_ar: string | null;
  signals: Record<string, unknown>;
  statistics: Record<string, ServerSeriesStatistics>;
  protocol_code: string;
  protocol_version: string;
  limit_source_policy: string;
}

export interface ServerReferenceEquipment {
  id: string;
  equipment_code: string;
  name_ar: string;
  name_en: string;
  serial_number: string;
  certificate_no: string;
  calibrated_by: string;
  calibration_date: string;
  expiry_date: string;
  correction_table_jsonb: number[][] | null;
  is_active: boolean;
  expired: boolean;
  days_to_expiry: number;
}

export interface ServerReferenceStandard {
  id: string;
  name: string;
  lot_number: string;
  purity_percent: string;
  prepared_at: string | null;
  expiry_date: string;
  expired: boolean;
  days_to_expiry: number;
}

export interface ServerFlowRateSetPoint {
  index: number;
  nominal: string;
  unit: string;
  lower_limit: string;
  upper_limit: string;
  readings_per_set_point: number;
  field_key: string;
}

export interface ServerFlowRateDefinition {
  test_code: string;
  test_name_ar: string;
  test_name_en: string;
  protocol_code: string;
  protocol_version: string;
  set_points: ServerFlowRateSetPoint[];
  readings_per_set_point: number;
  acceptance: { accuracy_pct: string; accuracy_band: string; rsd_pct: string };
  limits: {
    accuracy: { id: string; value: string; unit: string; approval_status: string; note_ar: string | null };
    rsd: { id: string; value: string; unit: string; approval_status: string; note_ar: string | null };
  };
}

export interface ServerFlowRateSetPointResult {
  index: number;
  nominal: string;
  readings: (string | null)[];
  count: number;
  complete: boolean;
  mean: string | null;
  sd: string | null;
  rsd_pct: string | null;
  accuracy_pct: string | null;
  lower_limit: string;
  upper_limit: string;
  accuracy_status: string;
  rsd_status: string;
  status: string;
}

export interface ServerFlowRateEvaluation {
  set_points: ServerFlowRateSetPointResult[];
  overall: string;
  complete: boolean;
  max_abs_accuracy: string | null;
  max_rsd: string | null;
  accuracy_limit: string;
  rsd_limit: string;
  acceptance: { accuracy_pct: string; rsd_pct: string; accuracy_band: string };
  test_code: string;
  protocol_version: string;
}

export interface ServerRunSummary {
  id: string;
  execution_code: string;
  instrument_id: string;
  overall_status: Status;
  run_type: RunRecord['runType'];
  analyst_id: string;
  is_locked: boolean;
  started_at: string;
  completed_at: string | null;
}

export interface ServerMetricEvaluation {
  metric_key: string;
  value: string | null;
  unit: string;
  applied_limit_id: string | null;
  applied_source: LimitSource | null;
  comparator: string;
  limit_text: string;
  status: Status;
  message_ar?: string | null;
}

export interface ServerTestResult {
  test_code: string;
  status: Status;
  metric_evaluations: ServerMetricEvaluation[];
  notes_ar?: string | null;
  outputs?: Record<string, unknown>;
  /** Present on `GET /runs/{id}`: the inputs exactly as captured and signed. */
  raw_inputs?: Record<string, unknown>;
}

export interface ServerAttachment {
  id: string;
  instrument_id: string | null;
  run_id: string | null;
  test_result_id: string | null;
  file_name: string;
  mime_type: string;
  size_bytes: number;
  sha256_checksum: string;
  description_ar: string | null;
  supersedes_id: string | null;
  uploaded_by: string | null;
  created_at: string;
  download_url: string;
}

export interface ServerRun {
  id: string;
  execution_code: string;
  instrument_id: string;
  run_type: RunRecord['runType'];
  overall_status: Status;
  analyst_id: string;
  reviewer_id: string | null;
  qa_approver_id: string | null;
  limit_source_policy: LimitSource;
  ambient_temp_c: string | null;
  ambient_humidity: string | null;
  certificate_hash: string | null;
  is_locked: boolean;
  revision: number;
  started_at: string;
  completed_at: string | null;
  reviewed_at: string | null;
  qa_approved_at: string | null;
  breakdown_component: string | null;
  // names, not only ids: the flow-rate page has to show *who* reviewed and approved
  analyst_username?: string | null;
  reviewer_username?: string | null;
  qa_approver_username?: string | null;
  results: ServerTestResult[];
}

export interface ServerKpis {
  instruments: { total: number; in_calibration: number; due_within_30_days: number; overdue: number };
  runs: {
    completed: number;
    passed: number;
    pass_rate_percent: number | null;
    pending_qa_approval: number;
    locked: number;
    mean_approval_days: number | null;
  };
  compliance: {
    expired_reference_equipment: number;
    expired_reference_standards: number;
    open_maintenance_tickets: number;
    d2_lamp_alerts: number;
  };
  generated_at: string;
}

export interface ServerHealth {
  status: string;
  version: string;
  environment: string;
  components: Record<string, string>;
}

// ──────────────────────────────── endpoints ──────────────────────────────── //

export interface ServerManagedUser {
  id: string;
  username: string;
  email: string;
  full_name_ar: string;
  full_name_en: string;
  department_id: string | null;
  roles: string[];
  role_ranks: number[];
  is_active: boolean;
  must_change_password: boolean;
  is_locked: boolean;
  locked_until: string | null;
  failed_login_count: number;
  last_login_at: string | null;
  totp_enabled: boolean;
  created_at: string;
}

export interface ServerNotification {
  id: string;
  channel: string;
  severity: 'info' | 'warning' | 'critical' | string;
  title_ar: string;
  title_en: string | null;
  body_ar: string | null;
  payload: {
    kind?: string;
    code?: string;
    due_date?: string;
    days_remaining?: number;
    window?: string;
    entity_id?: string;
  } | null;
  created_at: string | null;
  sent_at: string | null;
  read_at: string | null;
}

export interface ServerWorkerStatus {
  broker_configured: boolean;
  broker: string;
  scheduled: { name: string; task: string; schedule: string }[];
  registered_tasks: string[];
  note_ar: string;
  note_en: string;
}

export interface ServerKpiReportResult {
  period: string;
  documents: { scope: string; document_id: string; path: string; bytes: number; sha256: string }[];
}

export interface ServerDeviation {
  id: string;
  reference: string;
  run_id: string;
  run_code: string | null;
  instrument_id: string;
  status: string;
  classification: string;
  title: string;
  description: string;
  root_cause_category: string | null;
  root_cause: string | null;
  immediate_action: string | null;
  capa_action: string | null;
  capa_notes: string | null;
  closure_notes: string | null;
  retest_run_id: string | null;
  raised_by: string;
  raised_at: string | null;
  investigated_by: string | null;
  investigated_at: string | null;
  closed_by: string | null;
  closed_at: string | null;
}

export interface ServerRoleOption {
  code: string;
  name_ar: string;
  name_en: string;
  rank: number;
  permissions: string[];
  /** false when the role outranks you or would break separation of duties */
  assignable: boolean;
}

/** One permission the server enforces, as the matrix screen lists it. */
export interface ServerPermission {
  code: string;
  name_ar: string;
  name_en: string;
  group: string;
  is_signature: boolean;
}

/** One role with the permissions it actually carries. */
export interface ServerRoleMatrix {
  code: string;
  name_ar: string;
  name_en: string;
  rank: number;
  /** what requests actually get today: the code baseline plus what was granted */
  permissions: string[];
  /** the floor the deployed policy requires; it cannot be withdrawn from a screen */
  baseline: string[];
  /** granted from the matrix on top of the baseline */
  granted: string[];
}

export interface ServerPermissionMatrix {
  permissions: ServerPermission[];
  roles: ServerRoleMatrix[];
}

/** One account and the permissions its roles give it. */
export interface ServerPersonPermissions {
  id: string;
  username: string;
  full_name_ar: string;
  full_name_en: string;
  department_id: string | null;
  roles: string[];
  is_active: boolean;
  /** what a request from this account gets today — empty for a disabled account */
  permissions: string[];
  /** the same list regardless of whether the account is enabled */
  roles_only: string[];
  /** the ones added from the matrix on top of the deployed policy */
  granted: string[];
}

export interface ServerTestStatus {
  test_code: string;
  name_ar: string;
  name_en: string;
  module: string;
  sequence_order: number;
  standard_ref: string;
  is_active: boolean;
  is_mandatory: boolean;
  limits_count: number;
  updated_at: string | null;
}

export interface ServerManualIndexItem {
  code: string;
  sequence_order: number;
  name_en: string;
  name_ar: string;
  module: string;
  standard_ref: string;
  is_active: boolean;
  overview_en: string | null;
  readings_count: number;
  equations_count: number;
  limits_count: number;
  references_count: number;
}

export interface ServerManualReading {
  key: string;
  label_en: string;
  label_ar: string | null;
  type: string;
  length: number | null;
  unit: string | null;
  required: boolean;
  options: string[];
  ideal_value: string | null;
  ideal_note: string | null;
}

export interface ServerManualChart {
  kind: 'line' | 'bar';
  x_label: string;
  y_label: string;
  points?: Array<{ x: number; y: number }>;
  bars?: Array<{ label: string; value: number; unit: string }>;
}

export interface ServerManualEntry {
  code: string;
  sequence_order: number;
  name_en: string;
  name_ar: string;
  module: string;
  standard_ref: string;
  is_active: boolean;
  is_mandatory: boolean;
  overview_en: string | null;
  procedure_en: string[];
  readings: ServerManualReading[];
  equations: Array<{ key: string; expression: string; description_en: string | null; decimals: number }>;
  evaluation: Array<{ metric: string; text_en: string }>;
  limits: Array<{
    metric_key: string;
    source_type: string;
    operator: string;
    min_value: string | null;
    max_value: string | null;
    unit: string | null;
    approval_status: string;
    flagged: boolean;
    note_ar: string | null;
  }>;
  references: string[];
  limit_notes: string[];
  chart: ServerManualChart | null;
  protocol_code: string;
  protocol_version: string;
}

export const api = {
  // auth
  /**
   * Password sign-in — one factor, as release 2.5.0 requires.
   *
   * The second factor (and its enrol / activate / disable / recovery routes) was removed
   * from the product with this release: the server no longer has those endpoints, so a
   * client that still offers them would only produce 404s under a login form.
   */
  login: (username: string, password: string) =>
    request<{ access_token: string; user: ServerUser }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  logout: () => request<{ logged_out: boolean }>('/auth/logout', { method: 'POST' }),
  me: () => request<ServerUser>('/auth/me'),
  changePassword: (current_password: string, new_password: string, reason: string) =>
    request<{ changed: boolean }>('/auth/change-password', {
      method: 'POST',
      body: JSON.stringify({ current_password, new_password, reason }),
    }),

  // system
  health: () => request<ServerHealth>('/health'),

  // report letterhead — the two reads are public: the sign-in screen needs them
  branding: () => request<Branding>('/branding'),
  updateBrandingHeader: (header_ar: string[], header_en: string[]) =>
    request<Branding>('/branding', {
      method: 'PUT',
      body: JSON.stringify({ header_ar, header_en }),
    }),
  resetBrandingHeader: () => request<Branding>('/branding/reset', { method: 'POST' }),
  uploadBrandingLogo: (file: File) => {
    const body = new FormData();
    body.append('file', file);
    return request<Branding>('/branding/logo', { method: 'POST', body });
  },
  deleteBrandingLogo: () => request<Branding>('/branding/logo', { method: 'DELETE' }),
  kpis: () => request<ServerKpis>('/kpis'),

  // catalogue
  instruments: () => request<ServerInstrument[]>('/instruments'),
  /**
   * Register a unit. The server assigns the next circle number for the department and
   * composes the label when none is sent; the client never chooses the number itself,
   * because two browsers adding a unit at the same moment must not both receive (2).
   */
  /**
   * Register a unit.
   *
   * The department and the register code are *not* parameters: the server derives the
   * department from the signed-in principal and composes the code from the category and
   * the number it issues. Sending them from here would let the browser name its own
   * identity, which is the one thing a register must not allow.
   */
  createInstrument: (body: {
    category: string;
    manufacturer: string;
    model: string;
    serial_number: string;
    part_number?: string | null;
    software_version?: string | null;
    calibration_freq_days?: number;
    label_ar?: string | null;
    label_en?: string | null;
    /** Only for a principal that is not department-scoped (a supervisor or an admin). */
    department_id?: string;
  }) => request<ServerInstrument>('/instruments', { method: 'POST', body: JSON.stringify(body) }),
  referenceEquipment: () => request<ServerReferenceEquipment[]>('/reference-equipment'),
  referenceStandards: () => request<ServerReferenceStandard[]>('/reference-standards'),
  departments: () =>
    request<Array<{ id: string; code: string; name_ar: string; name_en: string }>>('/departments'),

  /**
   * Publish an approved certificate to another department (release 2.5.0).
   *
   * The server gates it exactly as the official PDF is gated — locked, approved, fingerprint
   * recorded — and additionally requires `calibration.approve`, so only the office that
   * signed the certificate can publish it. The recipient list is the department catalogue, so
   * a target the laboratory switches on later needs no client change.
   */
  certificateShares: (runId: string) =>
    request<
      Array<{ id: string; department_id: string; department_code: string; shared_at: string | null; note?: string | null }>
    >(`/runs/${runId}/certificate/shares`),
  shareCertificate: (runId: string, body: { department_id: string; note?: string }) =>
    request<{ id: string; run_id: string; department_id: string; department_code: string; shared_at: string | null }>(
      `/runs/${runId}/certificate/share`,
      { method: 'POST', body: JSON.stringify(body) },
    ),
  protocols: () =>
    request<Array<{ id: string; protocol_code: string; version: string; status: string }>>('/protocols'),
  protocolDetail: (code: string) =>
    request<{
      id: string;
      protocol_code: string;
      version: string;
      status: string;
      tests: Array<{
        test_code: string;
        limits: Array<{
          id: string;
          metric_key: string;
          source_type: LimitSource;
          approval_status: string;
          operator: string;
          min_value: string | null;
          max_value: string | null;
          unit: string;
          flagged: boolean;
        }>;
      }>;
    }>(`/protocols/${code}`),

  // test lifecycle (Control Center) — the server owns the permission; the UI only
  // reflects `can_manage` and never decides on its own whether a toggle may be sent
  testStatuses: () =>
    request<{
      items: ServerTestStatus[];
      can_manage: boolean;
      protocol_code: string;
      enabled: number;
      total: number;
    }>('/tests'),
  setTestStatus: (code: string, is_active: boolean, reason: string) =>
    request<{ test_code: string; is_active: boolean; audit_action: string }>(
      `/tests/${code}/status`,
      { method: 'PATCH', body: JSON.stringify({ is_active, reason }) },
    ),

  // reference manual — documentation for the twenty tests
  manualIndex: () =>
    request<{
      protocol_code: string;
      protocol_version: string;
      title_en: string;
      items: ServerManualIndexItem[];
      count: number;
    }>('/reference-manual'),
  manualEntry: (code: string) => request<ServerManualEntry>(`/reference-manual/${code}`),

  // runs
  createRun: (payload: {
    instrument_id: string;
    reference_equipment_id?: string | null;
    run_type: RunRecord['runType'];
    ambient_temp_c?: number | null;
    ambient_humidity?: number | null;
    limit_source_policy: LimitSource;
    breakdown_component?: string | null;
  }) =>
    request<ServerRun>('/runs', {
      method: 'POST',
      // the server rejects runs without an idempotency key
      headers: { 'Idempotency-Key': `fe-${Date.now()}-${Math.random().toString(36).slice(2, 10)}` },
      body: JSON.stringify(payload),
    }),
  executeRun: (runId: string, raw_inputs: Record<string, Record<string, unknown>>, scope_tests?: string[]) =>
    request<{
      run: ServerRun;
      overall: Status;
      summary: { pass: number; fail: number; review: number; incomplete: number };
      results: ServerTestResult[];
    }>(`/runs/${runId}/execute`, {
      method: 'POST',
      body: JSON.stringify({ raw_inputs, scope_tests }),
    }),
  reviewRun: (runId: string, password: string, reason: string) =>
    request<ServerRun>(`/runs/${runId}/review`, {
      method: 'POST',
      body: JSON.stringify({ password, reason }),
    }),
  approveRun: (runId: string, password: string, reason: string) =>
    request<ServerRun>(`/runs/${runId}/approve`, {
      method: 'POST',
      body: JSON.stringify({ password, reason }),
    }),
  runs: (params: { page?: number; page_size?: number; status?: string } = {}) => {
    const query = new URLSearchParams();
    if (params.page) query.set('page', String(params.page));
    if (params.page_size) query.set('page_size', String(params.page_size));
    if (params.status) query.set('status', params.status);
    return request<ServerRunSummary[]>(`/runs${query.size ? `?${query}` : ''}`);
  },
  run: (runId: string) => request<ServerRun>(`/runs/${runId}`),
  pendingApprovals: () => request<ServerRunSummary[]>('/runs/pending/approvals'),

  // per-test workbench — definition and live recomputation for one test on one unit
  testDefinition: (
    testCode: string,
    params: { instrumentId?: string; limitSourcePolicy?: string } = {},
  ) => {
    const query = new URLSearchParams();
    if (params.instrumentId) query.set('instrument_id', params.instrumentId);
    if (params.limitSourcePolicy) query.set('limit_source_policy', params.limitSourcePolicy);
    const suffix = query.size ? `?${query}` : '';
    return request<ServerTestDefinition>(`/tests/${testCode}/definition${suffix}`);
  },
  testEvaluate: (
    testCode: string,
    body: {
      raw_inputs: Record<string, unknown>;
      instrument_id?: string | null;
      limit_source_policy?: string;
    },
  ) =>
    request<ServerTestEvaluation>(`/tests/${testCode}/evaluate`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // flow rate (T02) — the dedicated page's own two endpoints
  flowRateDefinition: () => request<ServerFlowRateDefinition>('/flow-rate'),
  flowRateCalculate: (readings: (number | string | null)[][]) =>
    request<ServerFlowRateEvaluation>('/flow-rate/calculate', {
      method: 'POST',
      body: JSON.stringify({ readings }),
    }),

  // governance
  approveLimit: (limitId: string, password: string, reason: string) =>
    request<{ id: string; approval_status: string }>(`/limits/${limitId}/approve`, {
      method: 'POST',
      body: JSON.stringify({ password, reason }),
    }),

  // maintenance
  tickets: () =>
    request<
      Array<{
        id: string;
        instrument_id: string;
        component_affected: string;
        description: string;
        required_tests: string[];
        status: string;
        resolved_at: string | null;
      }>
    >('/maintenance/tickets'),
  createTicket: (instrument_id: string, component_affected: string, description: string) =>
    request<{ id: string; required_tests: string[]; status: string }>('/maintenance/tickets', {
      method: 'POST',
      body: JSON.stringify({ instrument_id, component_affected, description }),
    }),
  resolveTicket: (ticketId: string) =>
    request<{ id: string; status: string }>(`/maintenance/tickets/${ticketId}/resolve`, {
      method: 'POST',
    }),

  // audit
  audit: (params: { page?: number; page_size?: number; action?: string } = {}) => {
    const query = new URLSearchParams();
    if (params.page) query.set('page', String(params.page));
    if (params.page_size) query.set('page_size', String(params.page_size));
    if (params.action) query.set('action', params.action);
    return request<
      Array<{
        id: string;
        at: string;
        actor_label: string;
        role_label: string | null;
        action: string;
        entity_type: string;
        entity_id: string;
        reason: string | null;
        hash: string;
        prev_hash: string;
      }>
    >(`/audit${query.size ? `?${query}` : ''}`);
  },
  verifyAudit: () =>
    request<{ ok: boolean; total: number; head: string; broken_at?: string | null }>('/audit/verify'),

  // evidence attachments
  attachments: (instrumentId: string) =>
    request<ServerAttachment[]>(`/instruments/${instrumentId}/attachments`),
  /**
   * Multipart upload. The checksum is computed by the server — sending one from
   * the browser would let the client choose what the record claims, so we never do.
   */
  uploadAttachment: (
    instrumentId: string,
    file: File,
    description: string,
    supersedesId?: string | null,
  ) => {
    const form = new FormData();
    form.append('file', file);
    form.append('description', description);
    if (supersedesId) form.append('supersedes_id', supersedesId);
    return request<ServerAttachment>(`/instruments/${instrumentId}/attachments`, {
      method: 'POST',
      body: form,
    });
  },

  // user administration (requires users.manage)
  users: (params: { q?: string; active?: boolean } = {}) => {
    const search = new URLSearchParams();
    if (params.q) search.set('q', params.q);
    if (params.active !== undefined) search.set('active', String(params.active));
    const suffix = search.toString() ? `?${search}` : '';
    return request<ServerManagedUser[]>(`/users${suffix}`);
  },
  roleOptions: () => request<ServerRoleOption[]>('/users/roles'),
  /**
   * Re-authenticate as another account to reach a screen only it can reach. The caller
   * supplies the *target's* password and code; the actor is recorded in the audit chain.
   */
  signInAs: (body: {
    username: string;
    password: string;
    reason: string;
  }) => request<{ on_behalf_of: { actor: string; reason: string }; user: { username: string } }>(
    '/auth/sign-in-as',
    { method: 'POST', body: JSON.stringify(body) },
  ),
  /** The whole role → permission matrix, and the catalogue of permissions. */
  permissionMatrix: () => request<ServerPermissionMatrix>('/users/permissions'),
  /** every account with the permissions its roles give it; a disabled account reaches none */
  permissionPeople: () => request<ServerPersonPermissions[]>('/users/permissions/people'),
  /**
   * Replace one role's permission list. The reason is mandatory and lands in the audit
   * chain: a permission is a control, not a preference.
   */
  setRolePermissions: (roleCode: string, permissions: string[], reason: string) =>
    request<{ code: string; permissions: string[]; added: string[]; removed: string[] }>(
      `/users/roles/${encodeURIComponent(roleCode)}/permissions`,
      { method: 'PUT', body: JSON.stringify({ permissions, reason }) },
    ),
  /**
   * Creating an identity is a GxP event, so the reason travels as a query
   * parameter and is stored in the audit chain verbatim.
   *
   * Release 2.5.0: the modal collects exactly five fields — username, password, the single
   * office, and the two full names. The address is derived by the server from the username
   * (the laboratory has no mail domain per department) and the department is inherited from
   * the account creating the user, so neither is a field a person has to fill or can get
   * wrong. ``reason`` is still sent, because the audit trail needs a sentence from the actor.
   */
  createUser: (body: {
    username: string;
    role: string;
    full_name_ar: string;
    full_name_en: string;
    password: string;
    department_id?: string | null;
    reason: string;
  }) => {
    const { reason, ...payload } = body;
    return request<ServerManagedUser>(`/users?reason=${encodeURIComponent(reason)}`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },
  updateUser: (
    userId: string,
    changes: {
      roles?: string[];
      is_active?: boolean;
      department_id?: string | null;
      email?: string;
      full_name_ar?: string;
      full_name_en?: string;
      reason: string;
    },
  ) => request<ServerManagedUser>(`/users/${userId}`, { method: 'PATCH', body: JSON.stringify(changes) }),
  resetUserPassword: (userId: string, newPassword: string, reason: string) =>
    request<{ user_id: string; must_change_password: boolean }>(`/users/${userId}/reset-password`, {
      method: 'POST',
      body: JSON.stringify({ new_password: newPassword, reason }),
    }),
  unlockUser: (userId: string, reason: string) =>
    request<{ user_id: string; is_locked: boolean }>(`/users/${userId}/unlock`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
  revokeUserSessions: (userId: string, reason: string) =>
    request<{ user_id: string; revoked: number }>(`/users/${userId}/revoke-sessions`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),

  // ── notifications & background jobs ───────────────────────────────────── //
  // A notice is addressed to a person, not to a department: these calls carry no
  // scope filter because the server derives the scope from the session.
  notifications: (params: { unreadOnly?: boolean; limit?: number } = {}) => {
    const search = new URLSearchParams();
    if (params.unreadOnly) search.set('unread_only', 'true');
    if (params.limit) search.set('limit', String(params.limit));
    const suffix = search.toString() ? `?${search}` : '';
    return request<ServerNotification[]>(`/notifications${suffix}`);
  },
  unreadNotificationCount: () =>
    request<{ unread: number }>('/notifications/unread-count'),
  markNotificationRead: (id: string) =>
    request<{ id: string; marked: boolean }>(`/notifications/${id}/read`, { method: 'POST' }),
  duePreview: () =>
    request<{ due_items: number; created: number; skipped_duplicates: number; dry_run: boolean }>(
      '/notifications/due-preview',
    ),
  generateNotifications: () =>
    request<{ due_items: number; created: number; skipped_duplicates: number }>(
      '/notifications/generate',
      { method: 'POST' },
    ),
  runKpiReport: (forDate?: string) =>
    request<ServerKpiReportResult>(
      `/reports/kpi/run${forDate ? `?for_date=${forDate}` : ''}`,
      { method: 'POST' },
    ),
  workerStatus: () => request<ServerWorkerStatus>('/worker/status'),

  // ── OOS deviations ────────────────────────────────────────────────────── //
  // Three phases, three permissions. The server refuses a phase to a principal
  // who lacks its permission, so the UI's job is to show the next step and the
  // reason it may be refused — not to decide whether it is allowed.
  deviations: (params: { status?: string; run_id?: string } = {}) => {
    const search = new URLSearchParams();
    if (params.status) search.set('status', params.status);
    if (params.run_id) search.set('run_id', params.run_id);
    const suffix = search.toString() ? `?${search}` : '';
    return request<ServerDeviation[]>(`/deviations${suffix}`);
  },
  deviation: (deviationId: string) => request<ServerDeviation>(`/deviations/${deviationId}`),
  raiseDeviation: (body: {
    run_id: string;
    title: string;
    description: string;
    classification: string;
  }) => request<ServerDeviation>('/deviations', { method: 'POST', body: JSON.stringify(body) }),
  startInvestigation: (deviationId: string, plan: string) =>
    request<ServerDeviation>(`/deviations/${deviationId}/investigate/start`, {
      method: 'POST',
      body: JSON.stringify({ plan }),
    }),
  recordInvestigation: (
    deviationId: string,
    body: { root_cause_category: string; root_cause: string; immediate_action: string },
  ) =>
    request<ServerDeviation>(`/deviations/${deviationId}/investigate`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  closeDeviation: (
    deviationId: string,
    body: {
      capa_action: string;
      capa_notes: string;
      closure_notes: string;
      retest_run_id?: string | null;
    },
  ) =>
    request<ServerDeviation>(`/deviations/${deviationId}/close`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  cancelDeviation: (deviationId: string, reason: string) =>
    request<ServerDeviation>(`/deviations/${deviationId}/cancel`, {
      method: 'POST',
      body: JSON.stringify({ reason }),
    }),
};


/** Download a server-generated report (PDF / XLSX) through the authenticated path. */
export async function downloadReport(path: string, fallbackName: string): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { credentials: 'include' });
  } catch (error) {
    throw new OfflineError(error);
  }
  if (response.status === 401) {
    const refreshed = await refreshSession();
    if (refreshed) {
      response = await fetch(`${API_BASE}${path}`, { credentials: 'include' });
    }
  }
  if (!response.ok) {
    let body: Envelope<unknown> | null = null;
    try {
      body = (await response.json()) as Envelope<unknown>;
    } catch {
      body = null;
    }
    throw new ApiError(
      response.status,
      body?.errors?.[0] ?? {
        code: 'DOWNLOAD_FAILED',
        field: null,
        message_ar: 'تعذر توليد الملف',
        message_en: 'The file could not be generated',
      },
    );
  }

  const disposition = response.headers.get('content-disposition') ?? '';
  const match = /filename\*=UTF-8''([^;]+)/.exec(disposition);
  const filename = match ? decodeURIComponent(match[1]) : fallbackName;

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 4000);
}

// ────────────────────────────── adapters ─────────────────────────────────── //
// The browser types are camelCase and the API is snake_case; these adapters keep
// the UI unchanged and are covered by tests/api.test.ts.

export function toInstrument(row: ServerInstrument, departmentCode = '—'): Instrument {
  return {
    id: row.id,
    assetCode: row.asset_code,
    departmentCode,
    category: row.category,
    manufacturer: row.manufacturer,
    model: row.model,
    partNumber: row.part_number ?? '',
    serialNumber: row.serial_number,
    softwareVersion: row.software_version ?? '',
    calibrationFreqDays: row.calibration_freq_days,
    lastCalibrationDate: row.last_calibration_date,
    nextDueDate: row.next_due_date,
    status: row.status,
    d2LampHours: row.d2_lamp_hours,
  };
}

export function toReferenceEquipment(row: ServerReferenceEquipment, departmentCode = '—'): ReferenceEquipment {
  return {
    id: row.id,
    departmentCode,
    code: row.equipment_code,
    nameAr: row.name_ar,
    nameEn: row.name_en,
    serialNumber: row.serial_number,
    certificateNo: row.certificate_no,
    calibratedBy: row.calibrated_by,
    calibrationDate: row.calibration_date,
    expiryDate: row.expiry_date,
    correctionTable: row.correction_table_jsonb ?? [],
    isActive: row.is_active,
  };
}

export function toReferenceStandard(row: ServerReferenceStandard) {
  return {
    id: row.id,
    name: row.name,
    lotNumber: row.lot_number,
    purityPercent: Number(row.purity_percent),
    preparedAt: row.prepared_at,
    expiryDate: row.expiry_date,
    expired: row.expired,
    daysToExpiry: row.days_to_expiry,
  };
}

export function toUserAccount(row: ServerUser, departmentCode = '—'): UserAccount {
  const role = (row.roles[0] ?? 'ANALYSIS') as UserAccount['role'];
  return {
    id: row.id,
    username: row.username,
    fullNameAr: row.full_name_ar,
    fullNameEn: row.full_name_en,
    role,
    departmentCode: row.department_code ?? departmentCode,
    isActive: true,
    lastLoginAt: null,
    mustChangePassword: row.must_change_password ?? false,
  };
}

/** Server test results → the shape the charts and tables already consume. */
/**
 * The API serialises `Decimal` as a JSON string to avoid binary-float drift. The
 * engines and charts work on numbers, so revive numeric strings here — once, at
 * the boundary — instead of letting `Number.isFinite` silently fail downstream.
 */
function reviveNumeric(value: unknown): unknown {
  if (typeof value === 'string') {
    if (value.trim() === '') return value;
    const n = Number(value);
    return Number.isFinite(n) ? n : value;
  }
  if (Array.isArray(value)) return value.map(reviveNumeric);
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>).map(([k, v]) => [k, reviveNumeric(v)]),
    );
  }
  return value;
}

export function toRunTestResults(results: ServerTestResult[]): RunTestResult[] {
  return results.map((result) => ({
    testCode: result.test_code,
    rawInputs: (result.raw_inputs ? reviveNumeric(result.raw_inputs) : {}) as RunTestResult['rawInputs'],
    outputs: (result.outputs ? reviveNumeric(result.outputs) : {}) as RunTestResult['outputs'],
    status: result.status,
    notes: result.notes_ar ?? undefined,
    metricEvaluations: result.metric_evaluations.map((m) => ({
      metricKey: m.metric_key,
      value: m.value === null ? null : Number(m.value),
      unit: m.unit,
      appliedLimitId: m.applied_limit_id,
      appliedSource: m.applied_source,
      comparator: m.comparator,
      limitText: m.limit_text,
      status: m.status,
      message: m.message_ar ?? undefined,
    })),
  }));
}

export function toRunRecord(
  run: ServerRun,
  opts: { instrumentName: string; analyst: string; reviewer?: string | null; qaApprover?: string | null },
): RunRecord {
  return {
    id: run.id,
    executionCode: run.execution_code,
    instrumentId: run.instrument_id,
    instrumentName: opts.instrumentName,
    protocolCode: 'SHIMADZU-LC2050C-UV-CAL',
    runType: run.run_type,
    ambientTempC: run.ambient_temp_c ? Number(run.ambient_temp_c) : 0,
    ambientHumidity: run.ambient_humidity ? Number(run.ambient_humidity) : 0,
    analyst: opts.analyst,
    reviewer: opts.reviewer ?? null,
    qaApprover: opts.qaApprover ?? null,
    overallStatus: run.overall_status,
    results: toRunTestResults(run.results),
    startedAt: run.started_at,
    completedAt: run.completed_at,
    isLocked: run.is_locked,
    certificateHash: run.certificate_hash,
    breakdownComponent: run.breakdown_component,
    revision: run.revision,
  };
}
