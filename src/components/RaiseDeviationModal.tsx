'use client';

/**
 * Raise an out-of-specification (OOS) deviation against a stored calibration run.
 *
 * Hotfix 2.5.2, defect 1. Until 2.5.1 this dialog existed in exactly one place — the
 * retired single-page workbench (`src/app/lab/page.tsx`) — while the screen analysts
 * actually use, `/lab/[unitId]/[testCode]`, offered nothing. A FAIL verdict therefore
 * had no route to the deviation register from the page that produced it.
 *
 * The dialog is extracted here, once, so both entry points (`/lab/[unitId]/[testCode]`
 * and `/qa`) and the register itself share one implementation: one set of field
 * constraints, one copy of the wording, one `raiseDeviation` call. Business logic does
 * not belong in a page component and must not be duplicated across two of them.
 *
 * The constraints below are the server's, not a guess:
 *   title           8 .. 200   (`RaiseDeviationRequest`, `extra="forbid"`)
 *   description    20 .. 8000
 *   classification CRITICAL | MAJOR | MINOR
 * The client mirrors them to disable the submit button early; the server remains the
 * authority and a rejection keeps every field the operator typed.
 */

import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Loader2 } from 'lucide-react';
import { useApp } from '@/components/AppProvider';
import { Field, Modal } from '@/components/ui';
import { ApiError, api, type ServerDeviation } from '@/core/api/client';

/** Server bounds, repeated here so the button and the message agree with the API. */
const TITLE_MIN = 8;
const DESCRIPTION_MIN = 20;
const DESCRIPTION_MAX = 8000;

const CLASSES = [
  { value: 'CRITICAL', ar: 'حرج', en: 'Critical' },
  { value: 'MAJOR', ar: 'جسيم', en: 'Major' },
  { value: 'MINOR', ar: 'بسيط', en: 'Minor' },
] as const;

export type DeviationClass = (typeof CLASSES)[number]['value'];

export type RaiseDeviationModalProps = {
  open: boolean;
  onClose: () => void;
  /** The saved run the deviation is raised against. */
  runId: string;
  /** Called after the server confirms, with the created deviation. */
  onRaised?: (deviation: ServerDeviation) => void;
  /** Prefills — the failing context travels from the page that knows it. */
  defaultTitle?: string;
  defaultDescription?: string;
  /** Human-readable context shown at the top (instrument, test code, failed metrics). */
  context?: { ar: string; en: string }[];
};

export function RaiseDeviationModal({
  open,
  onClose,
  runId,
  onRaised,
  defaultTitle = '',
  defaultDescription = '',
  context = [],
}: RaiseDeviationModalProps) {
  const { t, lang, notify } = useApp();
  const [title, setTitle] = useState(defaultTitle);
  const [description, setDescription] = useState(defaultDescription);
  const [classification, setClassification] = useState<DeviationClass>('MAJOR');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Re-seed when the dialog opens for a (possibly different) run. Without this the
  // second run opened from the same page would inherit the first run's wording.
  useEffect(() => {
    if (!open) return;
    setTitle(defaultTitle);
    setDescription(defaultDescription);
    setClassification('MAJOR');
    setError(null);
    setBusy(false);
  }, [open, defaultTitle, defaultDescription]);

  const trimmedTitle = title.trim();
  const trimmedDescription = description.trim();
  const titleTooShort = trimmedTitle.length < TITLE_MIN;
  const descriptionTooShort = trimmedDescription.length < DESCRIPTION_MIN;
  const descriptionTooLong = trimmedDescription.length > DESCRIPTION_MAX;
  const invalid = titleTooShort || descriptionTooShort || descriptionTooLong || !runId;

  const blockedReason = useMemo(() => {
    if (titleTooShort) return t(`العنوان: ${TITLE_MIN} أحرف على الأقل`, `Title: at least ${TITLE_MIN} characters`);
    if (descriptionTooShort)
      return t(`الوصف: ${DESCRIPTION_MIN} حرفاً على الأقل`, `Description: at least ${DESCRIPTION_MIN} characters`);
    if (descriptionTooLong)
      return t(`الوصف: ${DESCRIPTION_MAX} حرفاً كحد أقصى`, `Description: at most ${DESCRIPTION_MAX} characters`);
    if (!runId) return t('لا يوجد تشغيل محفوظ لربط الانحراف به', 'No saved run to attach the deviation to');
    return null;
  }, [titleTooShort, descriptionTooShort, descriptionTooLong, runId, t]);

  const submit = async () => {
    if (invalid || busy) return;
    setBusy(true);
    setError(null);
    try {
      const deviation = await api.raiseDeviation({
        run_id: runId,
        title: trimmedTitle,
        description: trimmedDescription,
        classification,
      });
      notify(
        'success',
        t('فُتح انحراف OOS', 'OOS deviation raised'),
        `${deviation.reference} · ${t('بانتظار تحقيق ضمان الجودة', 'awaiting QA investigation')}`,
      );
      onRaised?.(deviation);
      onClose();
    } catch (err) {
      // Keep every field as typed: re-entering a 40-line observation because the
      // session expired is how records get shortened and lose their value.
      setError(err instanceof ApiError ? err.text(lang) : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      width={640}
      onClose={() => (busy ? undefined : onClose())}
      title={t('فتح انحراف خارج المواصفة (OOS)', 'Raise an out-of-specification deviation')}
      footer={
        <>
          <button className="btn btn-ghost" onClick={onClose} disabled={busy}>
            {t('إلغاء', 'Cancel')}
          </button>
          <button className="btn btn-primary" onClick={() => void submit()} disabled={busy || invalid}>
            {busy ? <Loader2 size={15} className="animate-spin" /> : <AlertTriangle size={15} />}
            {busy ? t('جارٍ الفتح…', 'Raising…') : t('فتح الانحراف', 'Raise deviation')}
          </button>
        </>
      }
    >
      <p className="mb-3 text-[11.5px] leading-relaxed" style={{ color: 'var(--text-muted)' }}>
        {t(
          'الانحراف يوثّق الفشل ولا يغيّر نتيجته. يبقى التشغيل غير المطابق غير معتمد، ويُغلق الانحراف بإعادة اختبار ناجحة هي التي تحمل الشهادة.',
          'A deviation documents the failure without altering it. The failing run stays unapproved; the deviation closes against a passing retest, and the retest carries the certificate.',
        )}
      </p>

      {context.length > 0 && (
        <div
          className="mb-3 rounded-lg border px-3 py-2"
          style={{ borderColor: 'var(--border)', background: 'var(--surface-2)' }}
        >
          {context.map((row) => (
            <div key={row.en} className="flex flex-wrap items-center justify-between gap-2 py-0.5 text-[11.5px]">
              <span style={{ color: 'var(--text-muted)' }}>{t(row.ar, row.en)}</span>
              <span className="text-[11.5px]">{row.en}</span>
            </div>
          ))}
        </div>
      )}

      <Field
        label={t('عنوان الانحراف', 'Deviation title')}
        hint={t(`إلزامي · ${TITLE_MIN} أحرف على الأقل`, `Required · at least ${TITLE_MIN} characters`)}
      >
        <input
          className="input"
          value={title}
          maxLength={200}
          disabled={busy}
          onChange={(event) => setTitle(event.target.value)}
          placeholder={t('مثال: فشل مطابقة في اختبار الدقة بعد المعايرة', 'e.g. Accuracy test out of tolerance after calibration')}
        />
      </Field>

      <div className="mt-2">
        <Field
          label={t('الوصف والملاحظة الأولية', 'Description and initial observation')}
          hint={t(
            `إلزامي · ${DESCRIPTION_MIN} حرفاً على الأقل (${trimmedDescription.length}/${DESCRIPTION_MAX})`,
            `Required · at least ${DESCRIPTION_MIN} characters (${trimmedDescription.length}/${DESCRIPTION_MAX})`,
          )}
        >
          <textarea
            className="textarea"
            rows={4}
            value={description}
            maxLength={DESCRIPTION_MAX}
            disabled={busy}
            onChange={(event) => setDescription(event.target.value)}
          />
        </Field>
      </div>

      <div className="mt-2">
        <Field
          label={t('التصنيف', 'Classification')}
          hint={t(
            'الانحراف الحرج يتطلب أن يغلقه شخص آخر غير المحقّق عند توفّر مسؤول جودة ثانٍ.',
            'A critical deviation must be closed by someone other than the investigator when a second QA officer exists.',
          )}
        >
          <select
            className="input"
            value={classification}
            disabled={busy}
            onChange={(event) => setClassification(event.target.value as DeviationClass)}
          >
            {CLASSES.map((row) => (
              <option key={row.value} value={row.value}>
                {t(row.ar, row.en)}
              </option>
            ))}
          </select>
        </Field>
      </div>

      {error && (
        <p className="mt-3 rounded-lg px-3 py-2 text-[11.5px]" style={{ background: 'rgba(180,35,24,.10)', color: 'var(--fail)' }}>
          {error}
        </p>
      )}
      {!error && blockedReason && (
        <p className="mt-3 text-[10.5px]" style={{ color: 'var(--text-muted)' }}>
          {blockedReason}
        </p>
      )}
    </Modal>
  );
}

export default RaiseDeviationModal;
