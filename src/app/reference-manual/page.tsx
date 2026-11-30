'use client';

/**
 * The reference manual, as a page of its own.
 *
 * Hotfix 2.5.2, defect 3. `/reference-manual` was linked from the test-execution page
 * ("الدليل المرجعي" / "Reference manual") and answered 404: the manual existed only as
 * a tab inside `/control`, and `/control` is behind `settings.manage`, which an analyst
 * does not hold. The two roles who need the manual most — the person at the bench and
 * the manager reviewing their work — could not reach it at all.
 *
 * The route is the fix rather than a link to `/control?tab=manual`, because the tab
 * would inherit the wrong permission gate. The server already has the boundary right:
 * `GET /reference-manual*` requires `instruments.view`, which every role holds, while
 * exporting a section as PDF requires `reports.export`. Those are the gates used here.
 *
 * No `<Shell>` wrapper: the layout in `src/app/layout.tsx` already provides it. Wrapping
 * it again would nest a second navigation frame around the page.
 */

import { BookOpen, Lock } from 'lucide-react';
import { useApp } from '@/components/AppProvider';
import { ReferenceManual } from '@/components/ReferenceManual';
import { Card } from '@/components/ui';

export default function ReferenceManualPage() {
  const { t, can, ready } = useApp();

  // `can()` reads the session, which resolves after the first paint. Rendering the
  // refusal before the session exists would flash "not allowed" at an entitled user.
  if (!ready) return null;

  if (!can('instruments.view')) {
    return (
      <Card title={t('الدليل المرجعي', 'Reference manual')}>
        <div className="flex items-start gap-2 text-[12px]" style={{ color: 'var(--warn)' }}>
          <Lock size={15} />
          <p>
            {t(
              'الدليل المرجعي متاح لكل من يملك صلاحية عرض الأجهزة. دورك الحالي لا يملكها.',
              'The reference manual is available to anyone who can view instruments. Your current role cannot.',
            )}
          </p>
        </div>
      </Card>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2">
        <BookOpen size={18} style={{ color: 'var(--accent)' }} />
        <h1 className="text-[15px] font-bold">{t('الدليل المرجعي للاختبارات', 'Reference manual for the test methods')}</h1>
      </div>
      <ReferenceManual />
    </div>
  );
}
