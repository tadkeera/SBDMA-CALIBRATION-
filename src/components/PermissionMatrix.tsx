'use client';

/**
 * The role → permission matrix: who may do what, in one screen.
 *
 * This is the panel the laboratory asked for — see every permission, see which role holds
 * it, and change a role's list without reading `app/core/rbac.py`. Three rules shape it:
 *
 *  1. **The server is the authority, on both sides.** The permission catalogue and the
 *     matrix come from `GET /users/permissions`; a save goes to
 *     `PUT /users/roles/{role}/permissions`, is checked against the actor's own authority
 *     and is written to the audit chain with its reason. The screen never decides what is
 *     allowed — it only shows what the server answered.
 *  2. **A baseline is a floor, not a default.** Permissions the deployed policy grants an
 *     office are marked «مُثبَّتة» and cannot be unticked here: the code would grant them on
 *     the next request anyway, so allowing the tick would make the screen lie. Withdrawing
 *     one is a release — and the screen says exactly that.
 *  3. **Nothing is saved silently.** The reason field is required, the diff is shown before
 *     the save, and after it the reader is told what was added and what was removed.
 */

import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCheck,
  Loader2,
  Lock,
  RefreshCw,
  Save,
  Search,
  ShieldCheck,
  Undo2,
  Users,
} from 'lucide-react';

import { useApp } from '@/components/AppProvider';
import { Card, EmptyState, Metric, Skeleton } from '@/components/ui';
import {
  ApiError,
  api,
  type ServerPermission,
  type ServerPermissionMatrix,
  type ServerPersonPermissions,
  type ServerRoleMatrix,
} from '@/core/api/client';

const GROUP_LABELS: Record<string, { ar: string; en: string }> = {
  instruments: { ar: 'الأجهزة', en: 'Instruments' },
  calibration: { ar: 'المعايرة', en: 'Calibration' },
  limits: { ar: 'حدود القبول', en: 'Limits' },
  formulas: { ar: 'المعادلات', en: 'Formulas' },
  reports: { ar: 'التقارير', en: 'Reports' },
  audit: { ar: 'التدقيق', en: 'Audit' },
  settings: { ar: 'الإعدادات', en: 'Settings' },
  users: { ar: 'المستخدمون', en: 'Users' },
  maintenance: { ar: 'الصيانة', en: 'Maintenance' },
  attachments: { ar: 'المرفقات', en: 'Attachments' },
  deviations: { ar: 'الانحرافات', en: 'Deviations' },
  authority: { ar: 'منح الاعتماد', en: 'Authority' },
  tests: { ar: 'حالة الاختبارات', en: 'Test status' },
};

export function PermissionMatrix() {
  const { t, lang } = useApp();
  const [view, setView] = useState<'roles' | 'people'>('roles');

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-1.5">
        {(
          [
            ['roles', t('الأدوار', 'Roles'), ShieldCheck],
            ['people', t('المستخدمون', 'People'), Users],
          ] as const
        ).map(([key, text, Icon]) => (
          <button
            key={key}
            onClick={() => setView(key)}
            className="btn"
            style={{
              background: view === key ? 'var(--brand)' : 'var(--surface-2)',
              color: view === key ? '#fff' : 'var(--text)',
              border: '1px solid var(--border)',
            }}
          >
            <Icon size={14} /> {text}
          </button>
        ))}
        <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>
          {t(
            'الصلاحيات نفسها من جهتين: ما يحمله الدور، وما يصل إليه الحساب',
            'The same grants from both sides: what the role carries, what the account reaches',
          )}
        </span>
      </div>
      {view === 'roles' ? <RolesView /> : <PeopleView />}
    </div>
  );
}

function RolesView() {
  const { t, lang, notify } = useApp();

  const [matrix, setMatrix] = useState<ServerPermissionMatrix | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [role, setRole] = useState<string>('');
  const [draft, setDraft] = useState<Set<string>>(new Set());
  const [reason, setReason] = useState('');
  const [saving, setSaving] = useState(false);
  const [flash, setFlash] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    setLoading(true);
    try {
      const data = await api.permissionMatrix();
      setMatrix(data);
      setRole((current) => current || data.roles[0]?.code || '');
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.text(lang)
          : t('تعذر تحميل مصفوفة الصلاحيات.', 'The permission matrix could not be loaded.'),
      );
    } finally {
      setLoading(false);
    }
  }, [lang, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const current: ServerRoleMatrix | undefined = useMemo(
    () => matrix?.roles.find((row) => row.code === role),
    [matrix, role],
  );

  // the draft starts from what the role carries today, every time the role changes
  useEffect(() => {
    setDraft(new Set(current?.permissions ?? []));
    setReason('');
    setFlash(null);
  }, [current?.code, current?.permissions.join(',')]); // eslint-disable-line react-hooks/exhaustive-deps

  const baseline = useMemo(() => new Set(current?.baseline ?? []), [current]);
  const added = useMemo(
    () => [...draft].filter((code) => !(current?.permissions ?? []).includes(code)).sort(),
    [draft, current],
  );
  const removed = useMemo(
    () => (current?.permissions ?? []).filter((code) => !draft.has(code)).sort(),
    [draft, current],
  );
  const dirty = added.length > 0 || removed.length > 0;

  const grouped = useMemo(() => {
    const out = new Map<string, ServerPermission[]>();
    for (const permission of matrix?.permissions ?? []) {
      const key = permission.group;
      out.set(key, [...(out.get(key) ?? []), permission]);
    }
    return [...out.entries()];
  }, [matrix]);

  const toggle = (code: string) => {
    if (baseline.has(code)) return; // a floor: withdrawing it is a release, not a click
    setDraft((previous) => {
      const next = new Set(previous);
      if (next.has(code)) next.delete(code);
      else next.add(code);
      return next;
    });
    setFlash(null);
  };

  const save = async () => {
    if (!current || !dirty || saving) return;
    if (reason.trim().length < 8) {
      notify(
        'error',
        t('السبب مطلوب', 'A reason is required'),
        t('اكتب سبب التغيير (8 أحرف على الأقل) — يُحفظ في سجل التدقيق.', 'Write why (8 characters or more) — it is stored in the audit trail.'),
      );
      return;
    }
    setSaving(true);
    try {
      const result = await api.setRolePermissions(current.code, [...draft].sort(), reason.trim());
      notify(
        'success',
        t('حُفظت صلاحيات الدور', 'Role permissions saved'),
        `${current.code} · +${result.added.length} / −${result.removed.length}`,
      );
      setFlash(
        t(
          `أُضيف: ${result.added.join('، ') || '—'} · سُحب: ${result.removed.join('، ') || '—'}`,
          `Added: ${result.added.join(', ') || '—'} · removed: ${result.removed.join(', ') || '—'}`,
        ),
      );
      setReason('');
      await load();
    } catch (cause) {
      notify(
        'error',
        t('لم تُحفظ الصلاحيات', 'Permissions were not saved'),
        cause instanceof ApiError ? cause.text(lang) : String(cause),
      );
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <Skeleton rows={8} />;

  if (error || !matrix) {
    return (
      <Card>
        <p className="flex items-start gap-2 text-[12px]" style={{ color: 'var(--fail)' }}>
          <AlertTriangle size={14} className="mt-0.5 shrink-0" /> {error}
        </p>
        <button className="btn btn-ghost mt-3" onClick={() => void load()}>
          <RefreshCw size={14} /> {t('إعادة المحاولة', 'Try again')}
        </button>
      </Card>
    );
  }

  if (matrix.roles.length === 0) {
    return <EmptyState title={t('لا توجد أدوار', 'No roles')} detail={t('شغّل البذور لإنشاء الأدوار.', 'Seed the roles first.')} />;
  }

  const label = (row: { name_ar: string; name_en: string; code: string }) =>
    lang === 'ar' ? row.name_ar || row.code : row.name_en || row.code;

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Metric label={t('الصلاحيات المعرَّفة', 'Permissions defined')} value={matrix.permissions.length} />
        <Metric label={t('الأدوار', 'Roles')} value={matrix.roles.length} />
        <Metric
          label={t('صلاحيات موقَّعة', 'Signature permissions')}
          value={matrix.permissions.filter((permission) => permission.is_signature).length}
          hint={t('تُمنح بسلطة authority.grant', 'Granted through authority.grant')}
        />
        <Metric
          label={t('ممنوحة من الشاشة', 'Granted from this screen')}
          value={matrix.roles.reduce((total, row) => total + row.granted.length, 0)}
          tone="pass"
        />
      </div>

      <div className="grid gap-3 xl:grid-cols-[300px_1fr]">
        <Card title={t('الأدوار', 'Roles')} subtitle={t('اختر دوراً لعرض صلاحياته وتعديلها', 'Pick a role to see and edit its permissions')} dense>
          <ul>
            {matrix.roles.map((row) => (
              <li key={row.code}>
                <button
                  onClick={() => setRole(row.code)}
                  className="w-full border-b px-3 py-2 text-start"
                  style={{
                    borderColor: 'var(--border)',
                    background: role === row.code ? 'var(--brand-soft)' : 'transparent',
                  }}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-[12px] font-semibold">{label(row)}</span>
                    <span className="font-mono text-[10px]" style={{ color: 'var(--text-muted)' }}>
                      {row.permissions.length}
                    </span>
                  </div>
                  <p className="font-mono text-[9.5px]" style={{ color: 'var(--text-muted)', direction: 'ltr' }}>
                    {row.code} · rank {row.rank}
                    {row.granted.length ? ` · +${row.granted.length}` : ''}
                  </p>
                </button>
              </li>
            ))}
          </ul>
        </Card>

        <Card
          title={`${label(current ?? matrix.roles[0])} — ${t('الصلاحيات', 'Permissions')}`}
          subtitle={t(
            'الصلاحيات المثبَّتة يمنحها البروتوكول المطبَّع ولا تُسحب من هنا؛ وما تضيفه يُدوَّن في سجل التدقيق بسببك.',
            'Ticked-as-locked permissions come from the deployed policy; additions are audited with your reason.',
          )}
          dense
          actions={
            <div className="flex items-center gap-1.5">
              <button className="btn btn-ghost" onClick={() => setDraft(new Set(current?.permissions ?? []))} disabled={!dirty}>
                <Undo2 size={14} /> {t('تراجع', 'Reset')}
              </button>
              <button className="btn btn-primary" onClick={() => void save()} disabled={!dirty || saving}>
                {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
                {saving ? t('جارٍ الحفظ…', 'Saving…') : t('حفظ الصلاحيات', 'Save permissions')}
              </button>
            </div>
          }
        >
          <div className="space-y-3 px-3 py-2">
            {grouped.map(([group, permissions]) => (
              <div key={group}>
                <p className="mb-1 text-[10.5px] font-bold" style={{ color: 'var(--text-muted)' }}>
                  {GROUP_LABELS[group] ? t(GROUP_LABELS[group].ar, GROUP_LABELS[group].en) : group}
                </p>
                <div className="grid gap-1 sm:grid-cols-2">
                  {permissions.map((permission) => {
                    const locked = baseline.has(permission.code);
                    const checked = draft.has(permission.code);
                    return (
                      <label
                        key={permission.code}
                        title={
                          locked
                            ? t('مثبَّتة في البروتوكول المطبَّع — سحبها يتطلب إصداراً جديداً', 'Locked by the deployed policy — withdrawing it needs a release')
                            : permission.code
                        }
                        className="flex cursor-pointer items-start gap-2 rounded-lg px-2 py-1.5"
                        style={{
                          background: checked ? 'var(--brand-soft)' : 'var(--surface-2)',
                          border: '1px solid var(--border)',
                          cursor: locked ? 'not-allowed' : 'pointer',
                          opacity: checked ? 1 : 0.75,
                        }}
                      >
                        <input
                          type="checkbox"
                          className="mt-0.5"
                          checked={checked}
                          disabled={locked}
                          onChange={() => toggle(permission.code)}
                          aria-label={permission.code}
                        />
                        <span className="min-w-0">
                          <span className="flex items-center gap-1 text-[11.5px] font-semibold">
                            {lang === 'ar' ? permission.name_ar : permission.name_en}
                            {locked && <Lock size={10} style={{ color: 'var(--text-muted)' }} />}
                            {permission.is_signature && (
                              <ShieldCheck size={11} style={{ color: 'var(--brand)' }} aria-label={t('صلاحية توقيع', 'signature')} />
                            )}
                          </span>
                          <span className="block font-mono text-[9.5px]" style={{ color: 'var(--text-muted)', direction: 'ltr' }}>
                            {permission.code}
                          </span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>

          <div className="border-t px-3 py-2" style={{ borderColor: 'var(--border)' }}>
            {dirty ? (
              <p className="mb-2 text-[11px]">
                <span style={{ color: 'var(--pass)' }}>+ {added.join('، ') || '—'}</span>
                {'  ·  '}
                <span style={{ color: 'var(--fail)' }}>− {removed.join('، ') || '—'}</span>
              </p>
            ) : (
              <p className="mb-2 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                {t('لم تتغيّر أي صلاحية بعد.', 'Nothing changed yet.')}
              </p>
            )}
            <div className="flex flex-wrap items-end gap-2">
              <label className="min-w-[240px] flex-1">
                <span className="mb-0.5 block text-[10.5px] font-semibold">
                  {t('سبب التغيير (يُحفظ في سجل التدقيق)', 'Why (stored in the audit trail)')}
                </span>
                <input
                  className="input text-[11.5px]"
                  value={reason}
                  onChange={(event) => setReason(event.target.value)}
                  placeholder={t('مثال: قرار ضمان الجودة بمنح المشرف قراءة سجل التدقيق', 'e.g. QA decision to let supervisors read the audit trail')}
                />
              </label>
              {flash && (
                <p className="flex items-center gap-1 text-[11px]" style={{ color: 'var(--pass)' }}>
                  <CheckCheck size={13} /> {flash}
                </p>
              )}
            </div>
          </div>
        </Card>
      </div>
    </div>
  );
}

/**
 * The per-account half: every account, the permissions its roles give it, and where each
 * one came from. Read-only on purpose — a permission is granted to an office, not to a
 * person; changing what one person may do means changing their roles, and that is the
 * register's job (with its own audit entry), not a tick here.
 */
function PeopleView() {
  const { t, lang } = useApp();
  const [rows, setRows] = useState<ServerPersonPermissions[] | null>(null);
  // the catalogue is the same one the role view lists: one request serves both, so a
  // permission the screen shows for a role is the permission it shows for a person
  const [catalogue, setCatalogue] = useState<ServerPermission[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<string>('');

  const load = useCallback(async () => {
    setError(null);
    try {
      const [data, matrix] = await Promise.all([api.permissionPeople(), api.permissionMatrix()]);
      setRows(data);
      setCatalogue(matrix.permissions);
      setSelected((current) => current || data[0]?.id || '');
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.text(lang)
          : t('تعذر تحميل صلاحيات المستخدمين.', 'The per-user permissions could not be loaded.'),
      );
    }
  }, [lang, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const all = rows ?? [];
    if (!needle) return all;
    return all.filter((row) =>
      [row.username, row.full_name_ar, row.full_name_en, ...row.roles]
        .join(' ')
        .toLowerCase()
        .includes(needle),
    );
  }, [rows, query]);

  // filtering must not leave the panel showing an account the list no longer offers
  useEffect(() => {
    if (filtered.length > 0 && !filtered.some((row) => row.id === selected)) {
      setSelected(filtered[0].id);
    }
  }, [filtered, selected]);

  const person = useMemo(
    () => (rows ?? []).find((row) => row.id === selected),
    [rows, selected],
  );

  if (error) {
    return (
      <Card>
        <p className="flex items-start gap-2 text-[12px]" style={{ color: 'var(--fail)' }}>
          <AlertTriangle size={14} className="mt-0.5 shrink-0" /> {error}
        </p>
        <button className="btn btn-ghost mt-3" onClick={() => void load()}>
          <RefreshCw size={14} /> {t('إعادة المحاولة', 'Try again')}
        </button>
      </Card>
    );
  }

  if (rows === null) return <Skeleton rows={8} />;

  // a disabled account keeps its roles but reaches nothing, so it is shown as it is
  const held = new Set(person?.permissions ?? []);

  return (
    <div className="grid gap-3 xl:grid-cols-[320px_1fr]">
      <Card
        title={t('الحسابات', 'Accounts')}
        subtitle={t('اختر حساباً لعرض كل صلاحية يصل إليها', 'Pick an account to see every permission it reaches')}
        dense
      >
        <div className="px-3 py-2">
          <label className="relative block">
            <Search size={13} className="absolute top-2.5 text-[color:var(--text-muted)]" style={{ insetInlineStart: 8 }} />
            <input
              className="input w-full text-[11.5px]"
              style={{ paddingInlineStart: 26 }}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={t('بحث بالاسم أو الدور…', 'Search by name or role…')}
            />
          </label>
        </div>
        <ul className="max-h-[560px] overflow-auto">
          {filtered.map((row) => (
            <li key={row.id}>
              <button
                onClick={() => setSelected(row.id)}
                className="w-full border-b px-3 py-2 text-start"
                style={{
                  borderColor: 'var(--border)',
                  background: selected === row.id ? 'var(--brand-soft)' : 'transparent',
                }}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[12px] font-semibold">
                    {lang === 'ar' ? row.full_name_ar : row.full_name_en}
                  </span>
                  <span className="font-mono text-[10px]" style={{ color: 'var(--text-muted)' }}>
                    {row.permissions.length}
                  </span>
                </div>
                <p className="font-mono text-[9.5px]" style={{ color: 'var(--text-muted)', direction: 'ltr' }}>
                  {row.username} · {row.roles.join(', ') || '—'}
                  {row.is_active ? '' : ` · ${lang === 'ar' ? 'معطَّل' : 'disabled'}`}
                </p>
              </button>
            </li>
          ))}
          {filtered.length === 0 && (
            <li className="px-3 py-4 text-[11.5px]" style={{ color: 'var(--text-muted)' }}>
              {t('لا حساب يطابق البحث.', 'No account matches.')}
            </li>
          )}
        </ul>
      </Card>

      <Card
        title={
          person
            ? `${lang === 'ar' ? person.full_name_ar : person.full_name_en} — ${t('الصلاحيات', 'Permissions')}`
            : t('الصلاحيات', 'Permissions')
        }
        subtitle={t(
          'ما يصل إليه الحساب فعلاً: مجموع أدواره. الصلاحيات التي يمنحها البروتوكول المطبَّع معتمدة، وما أُضيف من المصفوفة معلَّم.',
          'What the account actually reaches: the union of its roles. Policy permissions are marked, so is anything added from the matrix.',
        )}
        dense
      >
        {person && !person.is_active && (
          <p
            className="mx-3 mt-2 flex items-start gap-2 rounded-lg px-2 py-1.5 text-[11px]"
            style={{ background: 'var(--surface-2)', border: '1px solid var(--border)', color: 'var(--text-muted)' }}
          >
            <AlertTriangle size={13} className="mt-0.5 shrink-0" />
            {t(
              'هذا الحساب معطَّل: يحتفظ بأدواره لكنه لا يصل إلى أي صلاحية حتى يُفعَّل من سجل المستخدمين.',
              'This account is disabled: it keeps its roles but reaches no permission until it is enabled in the register.',
            )}
          </p>
        )}
        {!person ? (
          <EmptyState title={t('لا حساب', 'No account')} detail={t('اختر حساباً من القائمة.', 'Pick an account.')} />
        ) : (
          <div className="grid gap-1 px-3 py-2 sm:grid-cols-2">
            {catalogue.map((permission) => {
              const yes = held.has(permission.code);
              const added = person.granted.includes(permission.code);
              return (
                <div
                  key={permission.code}
                  className="flex items-start gap-2 rounded-lg px-2 py-1.5"
                  style={{
                    background: yes ? 'var(--brand-soft)' : 'var(--surface-2)',
                    border: '1px solid var(--border)',
                    opacity: yes ? 1 : 0.55,
                  }}
                >
                  <span className="mt-0.5 shrink-0" aria-hidden>
                    {yes ? (
                      <CheckCheck size={13} style={{ color: 'var(--brand)' }} />
                    ) : (
                      <Lock size={12} style={{ color: 'var(--text-muted)' }} />
                    )}
                  </span>
                  <span className="min-w-0">
                    <span className="flex items-center gap-1 text-[11.5px] font-semibold">
                      {lang === 'ar' ? permission.name_ar : permission.name_en}
                      {permission.is_signature && (
                        <ShieldCheck size={11} style={{ color: 'var(--brand)' }} aria-label={t('صلاحية توقيع', 'signature')} />
                      )}
                      {added && (
                        <span className="rounded px-1 text-[9px]" style={{ background: 'var(--brand)', color: '#fff' }}>
                          {t('مُضافة', 'added')}
                        </span>
                      )}
                    </span>
                    <span className="block font-mono text-[9.5px]" style={{ color: 'var(--text-muted)', direction: 'ltr' }}>
                      {permission.code}
                    </span>
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
