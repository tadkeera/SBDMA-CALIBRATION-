import Decimal from 'decimal.js';
import { LIMITS, TESTS } from '../protocol';
import type {
  AcceptanceLimit,
  LimitSource,
  MetricEvaluation,
  RunTestResult,
  Status,
  TestSpec,
} from '../types';
import { evalExpression, roundForDisplay } from './safeMath';

export const PREFERRED_SOURCE_ORDER: LimitSource[] = [
  'AUTHORITY_LIMIT',
  'INTEGRITY_GUIDE_CH2',
  'IOQ_PROTOCOL_CH4',
  'MANUFACTURER_SPEC',
  'SOP_LIMIT',
];

export interface EngineOptions {
  /** limit source the QA unit has designated for this run */
  policySource: LimitSource;
}

/** Select values that count as a failure — `FAIL`/`Failed`, case-insensitive. */
const FAIL_VALUES = new Set(['fail', 'failed', 'reject', 'rejected']);

export function isFailedValue(value: unknown): boolean {
  return typeof value === 'string' && FAIL_VALUES.has(value.trim().toLowerCase());
}

export function limitFor(
  testCode: string,
  metricKey: string,
  source: LimitSource,
  limits: AcceptanceLimit[] = LIMITS,
): AcceptanceLimit | undefined {
  return limits.find(
    (l) => l.testCode === testCode && l.metricKey === metricKey && l.sourceType === source,
  );
}

export function formatLimit(l: AcceptanceLimit | undefined): string {
  if (!l) return '—';
  const f = (v: number | null) =>
    v === null ? '—' : new Decimal(v).toDecimalPlaces(Math.abs(v) < 1 ? 5 : 3).toString();
  switch (l.operator) {
    case 'lte':
      return `≤ ${f(l.maxValue)} ${l.unit}`;
    case 'gte':
      return `≥ ${f(l.minValue)} ${l.unit}`;
    case 'abs_lte':
      return `|x| ≤ ${f(l.maxValue)} ${l.unit}`;
    case 'between':
      return `${f(l.minValue)} … ${f(l.maxValue)} ${l.unit}`;
    case 'equals':
      return `= ${f(l.minValue)} ${l.unit}`;
  }
}

function compare(value: number, l: AcceptanceLimit): boolean {
  switch (l.operator) {
    case 'lte':
      return l.maxValue !== null && value <= l.maxValue;
    case 'gte':
      return l.minValue !== null && value >= l.minValue;
    case 'abs_lte':
      return l.maxValue !== null && Math.abs(value) <= l.maxValue;
    case 'between':
      return l.minValue !== null && l.maxValue !== null && value >= l.minValue && value <= l.maxValue;
    case 'equals':
      return l.minValue !== null && value === l.minValue;
  }
}

/**
 * Governance guard: a metric can never be judged PASS while its governing limit is
 * unapproved or in conflict. This is the single choke point that enforces it.
 */
export function evaluateMetric(
  testCode: string,
  metricKey: string,
  value: number | null,
  source: LimitSource,
  unit: string,
  limits: AcceptanceLimit[] = LIMITS,
): MetricEvaluation {
  const limit = limitFor(testCode, metricKey, source, limits);
  const base: MetricEvaluation = {
    metricKey,
    value,
    unit: limit?.unit ?? unit,
    appliedLimitId: limit?.id ?? null,
    appliedSource: source,
    comparator: limit?.operator ?? '—',
    limitText: formatLimit(limit),
    status: 'INCOMPLETE',
  };
  if (!limit) {
    return {
      ...base,
      status: 'UNDER_REVIEW',
      message: 'لا يوجد حد قبول مسجل لهذا المقياس من المصدر المختار — يلزم اعتماد QA.',
    };
  }
  if (value === null || !Number.isFinite(value)) {
    return { ...base, status: 'INCOMPLETE', message: 'قيمة غير محسوبة أو غير صالحة.' };
  }
  if (limit.approvalStatus === 'REJECTED') {
    return { ...base, status: 'UNDER_REVIEW', message: 'الحد مرفوض من ضمان الجودة ولا يجوز استخدامه.' };
  }
  if (limit.approvalStatus === 'CONFLICT_REQUIRES_QA' || limit.approvalStatus === 'UNAPPROVED') {
    return {
      ...base,
      status: 'UNDER_REVIEW',
      message:
        limit.approvalStatus === 'CONFLICT_REQUIRES_QA'
          ? 'الحد متعارض أو موثّق الخطأ ويلزم حسم ضمان الجودة قبل إصدار الحكم.'
          : 'الحد غير معتمد من ضمان الجودة.',
    };
  }
  const ok = compare(value, limit);
  return {
    ...base,
    status: ok ? 'PASS' : 'FAIL',
    message: ok ? undefined : 'القيمة خارج حد القبول المعتمد — انحراف OOS.',
  };
}

function worstStatus(list: Status[]): Status {
  if (list.includes('FAIL')) return 'FAIL';
  if (list.includes('UNDER_REVIEW')) return 'UNDER_REVIEW';
  if (list.includes('INCOMPLETE')) return 'INCOMPLETE';
  return 'PASS';
}

export interface RunComputation {
  results: RunTestResult[];
  overall: Status;
  perTest: Record<string, RunTestResult>;
}

/** Execute every test in the protocol for a set of raw inputs. */
export function runCalibration(
  inputs: Record<string, Record<string, unknown>>,
  opts: EngineOptions,
  tests: TestSpec[] = TESTS,
  limits: AcceptanceLimit[] = LIMITS,
): RunComputation {
  const results: RunTestResult[] = [];

  for (const test of tests) {
    const raw = inputs[test.code] ?? {};
    const scope: Record<string, number | number[]> = {};
    const outputs: Record<string, number | number[] | string> = {};
    const inputErrors = validateInputs(test, raw);

    if (inputErrors.length) {
      results.push({
        testCode: test.code,
        rawInputs: raw,
        outputs: {},
        metricEvaluations: (test.code === 'T18' && raw.method === 'A' ? ['delta_a', 'stray_light_s'] : test.code === 'T18' ? ['a_max'] : test.metrics).map((m) =>
          evaluateMetric(test.code, m, null, opts.policySource, '', limits),
        ),
        status: 'INCOMPLETE',
      });
      continue;
    }

    // numeric coercion into scope
    for (const f of test.fields) {
      const v = raw[f.key];
      if (v === undefined || v === null || v === '') {
        if (f.type === 'number' || f.type === 'integer') scope[f.key] = 0;
        else if (f.type === 'series' || f.type === 'spectrum') scope[f.key] = [];
        continue;
      }
      if (f.type === 'series' || f.type === 'spectrum') {
        scope[f.key] = (Array.isArray(v) ? v : String(v).split(/[,;\s]+/))
          .map((x) => Number(x))
          .filter((x) => Number.isFinite(x));
      } else if (f.type === 'boolean') {
        scope[f.key] = v ? 1 : 0;
      } else if (f.type === 'select' || f.type === 'text') {
        // The v2 protocol writes PASS/FAIL; the earlier revision wrote Passed/Failed.
        // Both spellings must map to the same numeric value or the two engines would
        // disagree on a stored reading.
        scope[f.key] = isFailedValue(v) ? 0 : 1;
        outputs[f.key] = String(v);
      } else {
        scope[f.key] = Number(v);
      }
    }

    // sequential formula evaluation (later formulas may reference earlier outputs)
    const formulaErrors: string[] = [];
    for (const formula of test.formulas) {
      try {
        const value = evalExpression(formula.expression, scope);
        outputs[formula.key] = value as number | number[];
        if (typeof value === 'number') scope[formula.key] = value;
        else scope[formula.key] = value;
      } catch (err) {
        formulaErrors.push(`${formula.key}: ${(err as Error).message}`);
        outputs[formula.key] = `ERROR: ${(err as Error).message}`;
      }
    }

    const activeMetrics = test.code === 'T18'
      ? (raw.method === 'A' ? ['delta_a', 'stray_light_s'] : ['a_max'])
      : test.metrics;
    const metricEvaluations = activeMetrics.map((m) => {
      const v = typeof outputs[m] === 'number' ? (outputs[m] as number) : null;
      const unit = test.formulas.find((f) => f.key === m) ? unitFor(test, m) : '';
      return evaluateMetric(test.code, m, v, opts.policySource, unit, limits);
    });

    // select-field gates that are not plain numeric metrics
    const selectFailures: string[] = [];
    for (const f of test.fields) {
      if (f.type === 'select' && isFailedValue(raw[f.key])) selectFailures.push(f.labelAr);
    }

    const status = formulaErrors.length
      ? 'INCOMPLETE'
      : selectFailures.length
        ? 'FAIL'
        : worstStatus(metricEvaluations.map((m) => m.status));

    results.push({
      testCode: test.code,
      rawInputs: raw,
      outputs,
      metricEvaluations,
      status,
      notes: formulaErrors.length ? `تعذر حساب مقياس مطلوب: ${formulaErrors.join('؛ ')}` : (selectFailures.length ? `عناصر غير مطابقة: ${selectFailures.join('، ')}` : undefined),
    });
  }

  const overall = worstStatus(results.map((r) => r.status));
  const perTest: Record<string, RunTestResult> = {};
  results.forEach((r) => (perTest[r.testCode] = r));
  return { results, overall, perTest };
}

function unitFor(test: TestSpec, metric: string): string {
  const f = test.fields.find((x) => x.key === metric);
  return f?.unit ?? '—';
}

function validateInputs(test: TestSpec, raw: Record<string, unknown>): string[] {
  const errors: string[] = [];
  const method = test.code === 'T18' ? raw.method : undefined;
  for (const f of test.fields) {
    let required = f.required !== false;
    if (test.code === 'T18' && f.key === 'delta_a') required = method === 'A';
    if (test.code === 'T18' && f.key === 'a_max') required = method === 'B';
    const v = raw[f.key];
    if (v === undefined || v === null || v === '') {
      if (required) errors.push(`${f.key}: required`);
      continue;
    }
    if (f.type === 'select') {
      if (f.options && !f.options.includes(String(v))) errors.push(`${f.key}: invalid option`);
    } else if (f.type === 'series' || f.type === 'spectrum') {
      const values = Array.isArray(v) ? v : String(v).split(/[,;\s]+/).filter(Boolean);
      if (f.length !== undefined && values.length !== f.length) errors.push(`${f.key}: expected exactly ${f.length} readings`);
      if (values.some((x) => !Number.isFinite(Number(x)))) errors.push(`${f.key}: readings must be finite numbers`);
    } else if (f.type === 'integer') {
      if (!Number.isFinite(Number(v)) || !Number.isInteger(Number(v))) errors.push(`${f.key}: must be a finite integer`);
    } else if (f.type === 'number') {
      if (!Number.isFinite(Number(v))) errors.push(`${f.key}: must be finite`);
    }
  }
  const n = (key: string) => Number(raw[key]);
  const positiveSeries = (key: string) => {
    const values = raw[key];
    if (Array.isArray(values) && values.some((x) => !(Number(x) > 0))) errors.push(`${key}: all readings must be > 0`);
  };
  const increasingSeries = (key: string) => {
    const values = raw[key];
    if (Array.isArray(values) && values.some((x, i) => i > 0 && Number(x) <= Number(values[i - 1]))) errors.push(`${key}: readings must be strictly increasing`);
  };
  if (test.code === 'T01') for (const key of ['d2_energy', 'pulsation', 'noise']) if (n(key) < 0) errors.push(`${key}: must be >= 0`);
  if (test.code === 'T02') for (const key of ['flow_p1000', 'flow_p1500', 'flow_p2000']) positiveSeries(key);
  if (test.code === 'T03' && n('pulsation') < 0) errors.push('pulsation: must be >= 0');
  if (test.code === 'T04' && n('height_100') <= n('height_0')) errors.push('height_100-height_0: normalisation span must be > 0');
  if (test.code === 'T05') {
    for (const key of ['water_density', 'set_vol', 'n_injections']) if (!(n(key) > 0)) errors.push(`${key}: must be > 0`);
    if (!(n('w1') > n('w2'))) errors.push('w1-w2: pre-injection vial mass must exceed post-injection mass');
  }
  if (test.code === 'T06') { positiveSeries('volumes'); positiveSeries('linearity_areas'); positiveSeries('loop_areas'); increasingSeries('volumes'); }
  if (test.code === 'T08') { increasingSeries('t_set'); if (n('fluctuation') < 0) errors.push('fluctuation: must be >= 0'); }
  if (test.code === 'T09') { if (n('lamp_hours') < 0) errors.push('lamp_hours: must be >= 0'); for (const key of ['d2_energy', 'peak_205', 'valley_245', 'peak_273']) if (!(n(key) > 0)) errors.push(`${key}: must be > 0`); }
  if (test.code === 'T10') { positiveSeries('concs'); positiveSeries('heights'); increasingSeries('concs'); }
  if (test.code === 'T11' && n('noise') < 0) errors.push('noise: must be >= 0');
  if (test.code === 'T12') { positiveSeries('rt_values'); positiveSeries('areas'); if (!(n('area_sample_250') > 0)) errors.push('area_sample_250: must be > 0'); if (n('area_blank') < 0) errors.push('area_blank: must be >= 0'); }
  if (test.code === 'T14' || test.code === 'T15') {
    const low = test.code === 'T14' ? 200 : 400;
    const high = test.code === 'T14' ? 400 : 780;
    const readings = raw.measured_wavelengths as unknown[];
    if (n('crm_wavelength') < low || n('crm_wavelength') > high) errors.push(`crm_wavelength: must be within ${low}-${high} nm`);
    if (Array.isArray(readings) && readings.some((x) => Number(x) < low || Number(x) > high)) errors.push(`measured_wavelengths: readings must be within ${low}-${high} nm`);
  }
  if (test.code === 'T16' && !(n('crm_abs') > 0 && n('crm_abs') < 1)) errors.push('crm_abs: T16 applies only to 0 < CRM < 1.0 AU; exactly 1.0 AU requires QA classification');
  if (test.code === 'T17' && !(n('crm_abs') > 1)) errors.push('crm_abs: T17 applies only to CRM > 1.0 AU; exactly 1.0 AU requires QA classification');
  if (test.code === 'T16' || test.code === 'T17') positiveSeries('measured_abs');
  if (test.code === 'T18' && method !== 'A' && method !== 'B') errors.push('method: choose A or B');
  if (test.code === 'T18' && method === 'A' && !(n('delta_a') > 0)) errors.push('delta_a: must be > 0');
  if (test.code === 'T18' && method === 'B' && !(n('a_max') > 0)) errors.push('a_max: must be > 0');
  if (test.code === 'T19' && (!(n('abs_266') > 0) || !(n('abs_269') > 0))) errors.push('abs_266 and abs_269 must be > 0');
  if (test.code === 'T20') {
    for (const key of ['peak_height_h', 'blank_noise_h', 'w_005', 'd_leading', 'tr1', 'tr2', 'wh1', 'wh2']) if (!(n(key) > 0)) errors.push(`${key}: must be > 0`);
    if (!(n('tr2') > n('tr1'))) errors.push('tr2-tr1: second retention time must exceed first');
  }
  return errors;
}

export function dec(v: number, d: number) {
  return roundForDisplay(v, d);
}

/** Deterministic certificate fingerprint (SHA-256 via WebCrypto where available). */
export async function fingerprint(payload: unknown): Promise<string> {
  const json = JSON.stringify(payload);
  if (typeof crypto !== 'undefined' && crypto.subtle) {
    const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(json));
    return Array.from(new Uint8Array(buf))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
  }
  // fallback for non-secure contexts — same shape, weaker hash
  let h1 = 0x811c9dc5;
  for (let i = 0; i < json.length; i++) {
    h1 ^= json.charCodeAt(i);
    h1 = Math.imul(h1, 0x01000193) >>> 0;
  }
  return h1.toString(16).padStart(8, '0').repeat(8);
}
