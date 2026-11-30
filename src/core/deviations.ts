/**
 * The deviation vocabulary, transcribed from the server.
 *
 * Defect 2 (2.5.2): the deviations page had drifted from
 * ``backend/app/models/deviations.py``. It sent ``MATERIAL_FAILURE`` and
 * ``REFERENCE_STANDARD`` as root causes and ``RETRAINING`` and ``MATERIAL_REPLACED`` as
 * CAPA actions — four codes the model does not define — so every investigation or
 * closure submitted with one was refused with 422. A deviation could be raised and
 * never closed.
 *
 * These lists live here, outside the page, for one reason: ``tests/deviationCodes.test.ts``
 * imports them and compares them against the server's model text, so the next person to
 * add a code to one side is told to add it to the other.
 */

export const CLASSIFICATIONS = [
  { code: 'CRITICAL', ar: 'حرج', en: 'Critical' },
  { code: 'MAJOR', ar: 'جسيم', en: 'Major' },
  { code: 'MINOR', ar: 'بسيط', en: 'Minor' },
] as const;

/**
 * The eight root causes `ROOT_CAUSE_CATEGORIES` defines, in its order, with its spelling.
 */
export const ROOT_CAUSES = [
  { code: 'INSTRUMENT_FAULT', ar: 'عطل بالجهاز', en: 'Instrument fault' },
  { code: 'METHOD_ERROR', ar: 'خطأ في الطريقة', en: 'Method error' },
  { code: 'OPERATOR_ERROR', ar: 'خطأ من المنفّذ', en: 'Operator error' },
  { code: 'MATERIAL_STANDARD', ar: 'خلل في المواد أو المعيار', en: 'Material / standard failure' },
  { code: 'ENVIRONMENTAL', ar: 'ظروف بيئية', en: 'Environmental conditions' },
  { code: 'SOFTWARE', ar: 'خلل في البرمجيات', en: 'Software fault' },
  { code: 'NO_CAUSE_FOUND', ar: 'لم يُحدَّد سبب جذري', en: 'No root cause found' },
  { code: 'NOT_INVESTIGATED', ar: 'لم يُجرَ تحقيق', en: 'Not investigated' },
] as const;

export const CAPA_ACTIONS = [
  { code: 'INSTRUMENT_RESTORED', ar: 'إصلاح الجهاز وإعادته للخدمة', en: 'Instrument restored' },
  { code: 'RECALIBRATION_PERFORMED', ar: 'إعادة معايرة الجهاز', en: 'Recalibration performed' },
  { code: 'METHOD_REVISED', ar: 'تنقيح الطريقة', en: 'Method revised' },
  { code: 'RETRAINING_REQUIRED', ar: 'إلزام بإعادة تدريب المنفّذ', en: 'Retraining required' },
  { code: 'INSTRUMENT_RETIRED', ar: 'إخراج الجهاز من الخدمة', en: 'Instrument retired' },
  { code: 'NO_ACTION_REQUIRED', ar: 'لا يلزم إجراء تصحيحي', en: 'No action required' },
] as const;


/** The codes this client is allowed to send, for assertions and selects. */
export const ROOT_CAUSE_CODES = ROOT_CAUSES.map((row) => row.code);
export const CAPA_ACTION_CODES = CAPA_ACTIONS.map((row) => row.code);
export const CLASSIFICATION_CODES = CLASSIFICATIONS.map((row) => row.code);

/**
 * Retired vocabulary, kept only for display.
 *
 * A deviation raised before 2.5.2 may carry one of these. The row is historical
 * evidence: it must stay readable, and it must never be sent again. ``label()`` marks
 * such a value so nobody mistakes it for a current choice.
 */
export const LEGACY_LABELS: Record<string, { ar: string; en: string }> = {
  MATERIAL_FAILURE: { ar: 'خلل في المواد/الأعمدة', en: 'Material failure' },
  REFERENCE_STANDARD: { ar: 'معيار مرجعي غير صالح', en: 'Reference standard' },
  RETRAINING: { ar: 'إعادة تدريب المنفّذ', en: 'Retraining' },
  MATERIAL_REPLACED: { ar: 'استبدال المواد', en: 'Materials replaced' },
};

export function label<T extends { code: string; ar: string; en: string }>(
  list: readonly T[],
  code: string | null,
  lang: string,
): string {
  if (!code) return '—';
  const found = list.find((item) => item.code === code);
  if (found) return lang === 'ar' ? found.ar : found.en;
  const legacy = LEGACY_LABELS[code];
  if (legacy) return lang === 'ar' ? `${legacy.ar} (رمز قديم)` : `${legacy.en} (legacy code)`;
  return lang === 'ar' ? `رمز غير معروف: ${code}` : `Unknown code: ${code}`;
}
