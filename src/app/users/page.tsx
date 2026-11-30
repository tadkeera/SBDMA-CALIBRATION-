'use client';

import { useRouter } from 'next/navigation';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  KeyRound,
  Lock,
  LockOpen,
  LogIn,
  Search,
  ShieldAlert,
  ShieldCheck,
  UserCog,
  UserPlus,
  UserX,
} from 'lucide-react';
import { useApp } from '@/components/AppProvider';
import { Card, EmptyState, Field, Metric, Modal, Skeleton, Toolbar } from '@/components/ui';
import { ApiError, api, type ServerManagedUser, type ServerRoleOption } from '@/core/api/client';

/**
 * Account administration.
 *
 * The server is the authority on what may be granted: since 2.4.3 an office holding
 * ``authority.grant`` may appoint any role, including one above its own rank, and every
 * other office may only hand out what it holds itself. This page only *reflects* that
 * answer — it never decides it. The UI still marks the forbidden
 * options clearly instead of hiding them — an operator who cannot see why an
 * action is unavailable will keep retrying it, and "why" is an audit question.
 */
/** Roles whose session is not delegable: an approval signature belongs to a person. */
/**
 * Offices whose session may not be borrowed through "sign in as".
 *
 * The administrator's is excluded because a borrowed administrative session would let the
 * borrower administer the register as somebody else; the API refuses the same two and the
 * client only hides the button. (Until 2.5.0 this list named QA_APPROVER and SUPER_ADMIN;
 * the three-office model spells them CALIBRATION_MANAGER and ADMIN.)
 */
const SIGNATURE_ROLES = new Set(['CALIBRATION_MANAGER', 'ADMIN']);

export default function UsersPage() {
  const router = useRouter();
  const { t, lang, notify, can, user: me } = useApp();
  const allowed = can('users.manage');

  const [rows, setRows] = useState<ServerManagedUser[]>([]);
  const [roles, setRoles] = useState<ServerRoleOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [q, setQ] = useState('');
  const [onlyInactive, setOnlyInactive] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);

  const [createOpen, setCreateOpen] = useState(false);
  const [target, setTarget] = useState<ServerManagedUser | null>(null);
  // the switch dialog: reach a screen only another account can reach, without ever being
  // told that account's password out of band
  const [switchTo, setSwitchTo] = useState<ServerManagedUser | null>(null);

  const load = useCallback(async () => {
    if (!allowed) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const [users, roleOptions] = await Promise.all([
        api.users({ q: q || undefined, active: onlyInactive ? false : undefined }),
        api.roleOptions(),
      ]);
      setRows(users);
      setRoles(roleOptions);
    } catch (error) {
      notify(
        'error',
        t('تعذّر تحميل المستخدمين', 'Could not load users'),
        error instanceof ApiError ? error.text(lang) : String(error),
      );
    } finally {
      setLoading(false);
    }
  }, [allowed, lang, notify, onlyInactive, q, t]);

  useEffect(() => {
    void load();
  }, [load]);

  const stats = useMemo(
    () => ({
      total: rows.length,
      active: rows.filter((r) => r.is_active).length,
      locked: rows.filter((r) => r.is_locked).length,
      pending: rows.filter((r) => r.must_change_password).length,
    }),
    [rows],
  );

  const act = async (label: string, fn: () => Promise<unknown>, success: string) => {
    setBusy(label);
    try {
      await fn();
      notify('success', success);
      await load();
    } catch (error) {
      notify(
        'error',
        t('رُفض الإجراء', 'Action refused'),
        error instanceof ApiError ? error.text(lang) : String(error),
      );
    } finally {
      setBusy(null);
    }
  };

  if (!allowed) {
    return (
      <Card>
        <EmptyState
          title={t('غير مصرح', 'Not permitted')}
          detail={t(
            'إدارة الحسابات تتطلب صلاحية users.manage، وهي محصورة بمسؤولي النظام.',
            'Account administration requires users.manage, which only system administrators hold.',
          )}
        />
      </Card>
    );
  }

  return (
    <div className="space-y-3">
      <Toolbar>
        <div className="flex flex-wrap items-center gap-2">
          <label className="flex items-center gap-2 rounded-lg border px-2 py-1">
            <Search size={16} />
            <input
              className="w-full bg-transparent text-[12px] outline-none"
              value={q}
              onChange={(event) => setQ(event.target.value)}
              placeholder={t('بحث بالاسم أو البريد', 'Search name or e-mail')}
              aria-label={t('بحث', 'Search')}
            />
          </label>
          <label className="flex items-center gap-1.5 text-[12px]">
            <input
              type="checkbox"
              checked={onlyInactive}
              onChange={(event) => setOnlyInactive(event.target.checked)}
            />
            <span>{t('المعطّلون فقط', 'Disabled only')}</span>
          </label>
        </div>
        <button className="btn btn-primary" onClick={() => setCreateOpen(true)}>
          <UserPlus size={16} />
          {t('حساب جديد', 'New account')}
        </button>
      </Toolbar>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Metric label={t('إجمالي الحسابات', 'Accounts')} value={stats.total} />
        <Metric label={t('نشط', 'Active')} value={stats.active} tone="pass" />
        <Metric label={t('مقفل', 'Locked')} value={stats.locked} tone={stats.locked ? 'fail' : 'neutral'} />
        <Metric
          label={t('بانتظار تغيير كلمة المرور', 'Must change password')}
          value={stats.pending}
          tone={stats.pending ? 'warn' : 'neutral'}
        />
      </div>

      <Card
        title={t('سجل المستخدمين', 'User register')}
        subtitle={t(
          'الحسابات لا تُحذف مطلقاً — تُعطّل فقط، لتبقى التوقيعات التاريخية مرتبطة بأشخاص حقيقيين',
          'Accounts are never deleted, only disabled, so historical signatures keep pointing at real people',
        )}
      >
        {loading ? (
          <Skeleton rows={6} />
        ) : rows.length === 0 ? (
          <EmptyState title={t('لا يوجد مستخدمون مطابقون', 'No matching users')} />
        ) : (
          <div className="overflow-x-auto">
            <table className="table">
              <thead>
                <tr>
                  <th>{t('المستخدم', 'User')}</th>
                  <th>{t('الأدوار', 'Roles')}</th>
                  <th>{t('الحالة', 'Status')}</th>
                  <th>{t('آخر دخول', 'Last sign-in')}</th>
                  <th>{t('إجراءات', 'Actions')}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const isMe = row.id === me?.id;
                  return (
                    <tr key={row.id}>
                      <td>
                        {/* flex, not space-y: strong/span are inline, so vertical
                            spacing utilities had no effect and the three values
                            collapsed onto one line */}
                        <div className="flex flex-col gap-0.5">
                          <strong>{lang === 'ar' ? row.full_name_ar : row.full_name_en}</strong>
                          <span className="font-mono text-[11px] text-[var(--text-muted)]">{row.username}</span>
                          <span className="text-[11px] text-[var(--text-muted)]">{row.email}</span>
                        </div>
                      </td>
                      <td>
                        <div className="flex flex-wrap gap-1.5">
                          {row.roles.map((code) => (
                            <span key={code} className="chip font-mono text-[10.5px]">
                              {code}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td>
                        <div className="flex flex-wrap gap-1.5">
                          {row.is_active ? (
                            <span className="chip">
                              <ShieldCheck size={13} /> {t('نشط', 'Active')}
                            </span>
                          ) : (
                            <span className="chip">
                              <UserX size={13} /> {t('معطّل', 'Disabled')}
                            </span>
                          )}
                          {row.is_locked && (
                            <span className="chip">
                              <Lock size={13} /> {t('مقفل', 'Locked')}
                            </span>
                          )}
                          {row.must_change_password && (
                            <span className="chip">
                              <KeyRound size={13} /> {t('يجب تغيير الكلمة', 'Change required')}
                            </span>
                          )}
                          {isMe && <span className="chip">{t('أنت', 'You')}</span>}
                        </div>
                      </td>
                      <td className="font-mono text-[11px]">
                        {row.last_login_at
                          ? new Date(row.last_login_at).toLocaleString(lang === 'ar' ? 'ar-YE' : 'en-GB')
                          : '—'}
                      </td>
                      <td>
                        <div className="flex flex-wrap gap-1.5">
                          <button className="btn btn-ghost" onClick={() => setTarget(row)} disabled={isMe}>
                            <UserCog size={15} />
                            {t('إدارة', 'Manage')}
                          </button>
                          {/* A session may not be borrowed for an account carrying a
                              signature (the API refuses it): the signature is the person's. */}
                          {!isMe &&
                            row.is_active &&
                            !row.must_change_password &&
                            !row.roles.some((code) => SIGNATURE_ROLES.has(code)) && (
                              <button
                                className="btn btn-ghost"
                                onClick={() => setSwitchTo(row)}
                                title={t(
                                  'تنفيذ خطوة لا يملكها حسابك — بكلمة مرور ذلك الحساب، ويُدوَّن في سجل التدقيق',
                                  'Perform a step your account cannot — with that account’s password, audited',
                                )}
                              >
                                <LogIn size={15} />
                                {t('الدخول به', 'Sign in as')}
                              </button>
                            )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {createOpen && (
        <CreateUserDialog
          roles={roles}
          busy={busy !== null}
          onClose={() => setCreateOpen(false)}
          onSubmit={async (payload) => {
            await act(
              'create',
              () => api.createUser(payload),
              t('أُنشئ الحساب — عليه تغيير كلمة المرور عند أول دخول', 'Account created — must change password at first sign-in'),
            );
            setCreateOpen(false);
          }}
        />
      )}

      {switchTo && (
        <SignInAsDialog
          target={switchTo}
          onClose={() => setSwitchTo(null)}
          onSwitched={async () => {
            setSwitchTo(null);
            notify(
              'success',
              t('انتقلت الجلسة إلى الحساب الآخر', 'The session switched'),
              t('سُجّل الدخول بالنيابة في سجل التدقيق.', 'The sign-in on behalf was written to the audit trail.'),
            );
            router.replace('/');
          }}
        />
      )}

      {target && (
        <ManageUserDialog
          user={target}
          roles={roles}
          busy={busy !== null}
          onClose={() => setTarget(null)}
          onDone={() => {
            setTarget(null);
            void load();
          }}
        />
      )}
    </div>
  );
}

// ───────────────────────────── create ────────────────────────────────────── //

/**
 * The create-account modal — five fields, as the laboratory asked for.
 *
 * `username`, `password`, the single office (a `<select>`, not a checklist: a person holds
 * one office in this model), and the two full names. Nothing else is asked, because nothing
 * else is a decision the person creating the account has to make:
 *
 * * the e-mail address is derived by the server from the username;
 * * the department is inherited from the account that creates the user;
 * * the reason is composed from those fields unless the actor types one, and it is written
 *   to the audit chain either way.
 *
 * Two behaviours matter as much as the field list. The submit button is disabled while the
 * request is in flight and the handler refuses a second call (`busy` plus the `submitting`
 * ref), because a double-click on a slow connection used to create two identical accounts
 * and the second one failed on the unique constraint *after* the first had been audited. And
 * the form is validated against the server's own rules before it is sent, so the person
 * reads "the password needs 12 characters" instead of a 422 from an endpoint they cannot see.
 */
function CreateUserDialog({
  roles,
  busy,
  onClose,
  onSubmit,
}: {
  roles: ServerRoleOption[];
  busy: boolean;
  onClose: () => void;
  onSubmit: (payload: {
    username: string;
    full_name_ar: string;
    full_name_en: string;
    password: string;
    role: string;
    reason: string;
  }) => Promise<void>;
}) {
  const { t, lang } = useApp();
  const [form, setForm] = useState({
    username: '',
    full_name_ar: '',
    full_name_en: '',
    password: '',
    reason: '',
  });
  // the office is a single choice; the default is the least powerful one, never the most
  const selectable = roles.filter((role) => role.assignable);
  const [role, setRole] = useState<string>(selectable[0]?.code ?? 'ANALYSIS');
  const [submitting, setSubmitting] = useState(false);
  const inFlight = useRef(false);

  const problems = useMemo(() => {
    const list: string[] = [];
    if (!/^[a-z0-9][a-z0-9._-]{2,39}$/i.test(form.username.trim())) {
      list.push(t('اسم المستخدم: 3 أحرف على الأقل، حروف وأرقام ونقطة أو شرطة فقط', 'Username: 3+ characters, letters, digits, dot or dash'));
    }
    if (form.full_name_ar.trim().length < 3) list.push(t('الاسم العربي مطلوب', 'The Arabic name is required'));
    if (form.full_name_en.trim().length < 3) list.push(t('الاسم الإنجليزي مطلوب', 'The English name is required'));
    if (!role) list.push(t('اختر الدور', 'Choose the office'));
    if (form.password.length < 12) list.push(t('كلمة المرور: 12 حرفاً على الأقل', 'Password: at least 12 characters'));
    else if (!/[A-Z]/.test(form.password) || !/[a-z]/.test(form.password) || !/\d/.test(form.password) || !/[^A-Za-z0-9]/.test(form.password)) {
      list.push(t('كلمة المرور تحتاج حرفاً كبيراً وصغيراً ورقماً ورمزاً', 'The password needs upper, lower, digit and symbol'));
    }
    return list;
  }, [form, role, t]);

  const canSubmit = problems.length === 0 && !busy && !submitting;

  const submit = async () => {
    // the guard, not the disabled attribute, is what makes a double submit impossible:
    // a second click can arrive before React has re-rendered the button
    if (inFlight.current || problems.length > 0) return;
    inFlight.current = true;
    setSubmitting(true);
    try {
      await onSubmit({
        username: form.username.trim(),
        full_name_ar: form.full_name_ar.trim(),
        full_name_en: form.full_name_en.trim(),
        password: form.password,
        role,
        reason:
          form.reason.trim() ||
          `إنشاء حساب ${form.username.trim()} بدور ${role} من سجل المستخدمين`,
      });
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  };

  return (
    <Modal open title={t('إنشاء حساب مستخدم', 'Create account')} onClose={onClose}>
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          void submit();
        }}
      >
        <p className="text-[11px] text-[var(--text-muted)]">
          {t(
            'خمسة حقول فقط. يُسجَّل الإنشاء في سلسلة التدقيق بسبب مكتوب، ويبدأ الحساب بطلب تغيير كلمة المرور قبل أي عمل.',
            'Five fields only. The creation is written to the audit chain with a documented reason, and the account starts behind a forced password change.',
          )}
        </p>

        <Field label={t('اسم المستخدم', 'Username')}>
          <input
            className="input"
            value={form.username}
            onChange={(e) => setForm({ ...form, username: e.target.value })}
            dir="ltr"
            autoComplete="off"
            name="username"
            required
          />
        </Field>

        <Field
          label={t('كلمة المرور المؤقتة', 'Temporary password')}
          hint={t('12 حرفاً على الأقل، مع حرف كبير وصغير ورقم ورمز', 'At least 12 characters with upper, lower, digit and symbol')}
        >
          <input
            className="input"
            type="password"
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
            dir="ltr"
            autoComplete="new-password"
            name="password"
            required
          />
        </Field>

        <Field
          label={t('الدور', 'Office')}
          hint={t('دور واحد لكل شخص — الصلاحيات تأتي من الدور', 'One office per person — permissions come from it')}
        >
          <select
            className="input"
            value={role}
            onChange={(e) => setRole(e.target.value)}
            name="role"
            required
          >
            {selectable.map((option) => (
              <option key={option.code} value={option.code}>
                {lang === 'ar' ? option.name_ar : option.name_en} — {option.code}
              </option>
            ))}
          </select>
        </Field>

        <div className="grid gap-3 sm:grid-cols-2">
          <Field label={t('الاسم الكامل (عربي)', 'Full name (Arabic)')}>
            <input
              className="input"
              value={form.full_name_ar}
              onChange={(e) => setForm({ ...form, full_name_ar: e.target.value })}
              name="full_name_ar"
              required
            />
          </Field>
          <Field label={t('الاسم الكامل (إنجليزي)', 'Full name (English)')}>
            <input
              className="input"
              value={form.full_name_en}
              onChange={(e) => setForm({ ...form, full_name_en: e.target.value })}
              dir="ltr"
              name="full_name_en"
              required
            />
          </Field>
        </div>

        <Field
          label={t('سبب الإنشاء (اختياري — يُكتب تلقائياً إن تُرك فارغاً)', 'Reason (optional — composed for you if left blank)')}
        >
          <input
            className="input"
            value={form.reason}
            onChange={(e) => setForm({ ...form, reason: e.target.value })}
            placeholder={t('مثال: تعيين محلل جديد في قسم الفيزياء', 'e.g. onboarding a new analyst in the physics lab')}
            name="reason"
          />
        </Field>

        {problems.length > 0 && (form.username || form.password) && (
          <ul className="space-y-1 rounded-lg p-3 text-[11px]" style={{ background: 'rgba(180,35,24,.08)', color: 'var(--fail)' }}>
            {problems.map((problem) => (
              <li key={problem}>• {problem}</li>
            ))}
          </ul>
        )}

        <div className="flex justify-end gap-2">
          <button type="button" className="btn btn-ghost" onClick={onClose} disabled={submitting}>
            {t('إلغاء', 'Cancel')}
          </button>
          <button type="submit" className="btn btn-primary" disabled={!canSubmit}>
            {submitting ? t('جارٍ الإنشاء…', 'Creating…') : t('إنشاء', 'Create')}
          </button>
        </div>
      </form>
    </Modal>
  );
}

// ───────────────────────────── manage ────────────────────────────────────── //

function ManageUserDialog({
  user,
  roles,
  busy,
  onClose,
  onDone,
}: {
  user: ServerManagedUser;
  roles: ServerRoleOption[];
  busy: boolean;
  onClose: () => void;
  onDone: () => void;
}) {
  const { t, lang, notify } = useApp();
  const [reason, setReason] = useState('');
  const [selected, setSelected] = useState<string[]>(user.roles);
  const [password, setPassword] = useState('');

  const reasonOk = reason.trim().length >= 8;
  const run = async (label: string, fn: () => Promise<unknown>, ok: string) => {
    if (!reasonOk) {
      notify('warn', t('السبب مطلوب', 'A reason is required'), t('لا يقل عن 8 أحرف', 'At least 8 characters'));
      return;
    }
    try {
      await fn();
      notify('success', ok);
      onDone();
    } catch (error) {
      notify(
        'error',
        t('رُفض الإجراء', 'Action refused'),
        error instanceof ApiError ? error.text(lang) : String(error),
      );
    }
  };

  const rolesChanged = selected.length > 0 && [...selected].sort().join() !== [...user.roles].sort().join();

  return (
    <Modal open title={`${t('إدارة', 'Manage')} — ${user.username}`} onClose={onClose}>
      <div className="space-y-3">
        <Field label={t('سبب الإجراء (إلزامي)', 'Reason for the change (required)')}>
          <textarea className="textarea"
            rows={2}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={t('يُسجَّل حرفياً في سلسلة التدقيق', 'Recorded verbatim in the audit chain')}
          />
        </Field>

        <Field
          label={t('الأدوار', 'Roles')}
          hint={t(
            'لا تعدّل أدوارك أنت. من يحمل authority.grant (المدير الأعلى ومسؤول النظام) يمنح أي دور؛ وغيره لا يمنح إلا ما يملكه. وفصل المهام يبقى على مستوى التشغيل.',
            'You cannot edit your own roles. An office holding authority.grant (the super administrator and the system administrator) may grant any role; everyone else only what they hold. Segregation of duties still holds at run level.',
          )}
        >
          <RoleChecklist
            roles={roles}
            selected={selected}
            onToggle={(code) =>
              setSelected((prev) => (prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]))
            }
            disabledHint={t('غير قابل للإسناد من حسابك — الرتبة أو التوقيع يفوق ما تملكه', 'Not assignable from your account — its rank or signature is beyond what you hold')}
            lang={lang}
          />
        </Field>

        <div className="flex flex-wrap items-center gap-2">
          <button
            className="btn btn-ghost"
            disabled={busy || !rolesChanged}
            onClick={() =>
              run(
                'roles',
                () => api.updateUser(user.id, { roles: selected, reason: reason.trim() }),
                t('حُدّثت الأدوار', 'Roles updated'),
              )
            }
          >
            <UserCog size={15} /> {t('حفظ الأدوار', 'Save roles')}
          </button>

          <button
            className="btn btn-ghost"
            disabled={busy}
            onClick={() =>
              run(
                'active',
                () => api.updateUser(user.id, { is_active: !user.is_active, reason: reason.trim() }),
                user.is_active ? t('عُطّل الحساب', 'Account disabled') : t('أُعيد تفعيل الحساب', 'Account re-enabled'),
              )
            }
          >
            {user.is_active ? <UserX size={15} /> : <ShieldCheck size={15} />}
            {user.is_active ? t('تعطيل الحساب', 'Disable account') : t('إعادة التفعيل', 'Re-enable')}
          </button>

          {user.is_locked && (
            <button
              className="btn btn-ghost"
              disabled={busy}
              onClick={() =>
                run('unlock', () => api.unlockUser(user.id, reason.trim()), t('رُفع القفل', 'Lockout cleared'))
              }
            >
              <LockOpen size={15} /> {t('رفع القفل', 'Unlock')}
            </button>
          )}

          <button
            className="btn btn-ghost"
            disabled={busy}
            onClick={() =>
              run(
                'revoke',
                () => api.revokeUserSessions(user.id, reason.trim()),
                t('أُبطلت الجلسات', 'Sessions revoked'),
              )
            }
          >
            <Lock size={15} /> {t('إبطال الجلسات', 'Revoke sessions')}
          </button>
        </div>

        <Field
          label={t('إعادة تعيين كلمة المرور', 'Reset password')}
          hint={t(
            'تُبطل كل جلسات المستخدم فوراً ويُطلب منه التغيير عند الدخول. لا يمكنك إعادة تعيين كلمة مرور نفسك أو زميل معتمد.',
            'All of the user’s sessions are revoked immediately and a change is required at sign-in. You cannot reset your own password or a peer approver’s.',
          )}
        >
          <div className="flex flex-wrap items-center gap-2">
            <input className="input"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              dir="ltr"
              autoComplete="new-password"
              placeholder={t('كلمة مرور مؤقتة جديدة', 'New temporary password')}
            />
            <button
              className="btn btn-danger"
              disabled={busy || password.length === 0}
              onClick={() =>
                run(
                  'reset',
                  () => api.resetUserPassword(user.id, password, reason.trim()),
                  t('أُعيد التعيين وأُبطلت الجلسات', 'Password reset and sessions revoked'),
                )
              }
            >
              <KeyRound size={15} /> {t('إعادة تعيين', 'Reset')}
            </button>
          </div>
        </Field>
      </div>
    </Modal>
  );
}

/**
 * Multi-role assignment as a checkbox list.
 *
 * A user in this laboratory is routinely an analyst *and* a department supervisor, and the
 * form has to make "more than one role" the obvious, visible choice — chips read as a
 * single-choice filter to most operators. Each checkbox carries the role's permissions in
 * its tooltip so the person granting it can see what is being granted, and a role the
 * server will refuse (an office without ``authority.grant`` handing out a rank above its own,
 * or a signature it does not hold) is disabled rather than hidden: hiding it invites the
 * belief that the role does not exist.
 */
function RoleChecklist({
  roles,
  selected,
  onToggle,
  disabledHint,
  lang,
}: {
  roles: ServerRoleOption[];
  selected: string[];
  onToggle: (code: string) => void;
  disabledHint: string;
  lang: string;
}) {
  return (
    <div className="grid gap-1.5 sm:grid-cols-2" role="group" aria-label="roles">
      {roles.map((role) => {
        const checked = selected.includes(role.code);
        return (
          <label
            key={role.code}
            title={role.assignable ? `${role.name_ar} — ${role.permissions.join(', ')}` : disabledHint}
            className="flex cursor-pointer items-start gap-2 rounded-lg border px-2.5 py-1.5"
            style={{
              borderColor: checked ? 'var(--brand)' : 'var(--border)',
              background: checked ? 'rgba(33,105,94,.08)' : 'transparent',
              opacity: role.assignable ? 1 : 0.55,
              cursor: role.assignable ? 'pointer' : 'not-allowed',
            }}
          >
            <input
              type="checkbox"
              className="mt-0.5 h-3.5 w-3.5"
              style={{ accentColor: 'var(--brand)' }}
              checked={checked}
              disabled={!role.assignable}
              onChange={() => role.assignable && onToggle(role.code)}
              aria-label={role.code}
            />
            <span className="min-w-0">
              <span className="block text-[12px] font-semibold leading-tight">
                {lang === 'ar' ? role.name_ar : role.name_en}
              </span>
              <span className="block text-[10px]" style={{ color: 'var(--text-muted)' }}>
                {role.code}
                {!role.assignable && ' · '}
                {!role.assignable && <ShieldAlert size={10} className="inline" />}
              </span>
            </span>
          </label>
        );
      })}
    </div>
  );
}

// ─────────────────────────── switch session ───────────────────────────────── //

/**
 * Re-authenticate as another account.
 *
 * The password belongs to the *target* — this is not a way to bypass it, it is a way to stop
 * sharing it. The server refuses a target that carries an approval signature or that is
 * disabled, records ``SIGN_IN_ON_BEHALF`` with both people named, and the resulting session
 * carries the target's permissions and nothing else.
 */
function SignInAsDialog({
  target,
  onClose,
  onSwitched,
}: {
  target: ServerManagedUser;
  onClose: () => void;
  onSwitched: () => Promise<void> | void;
}) {
  const { t, notify, lang } = useApp();
  const [password, setPassword] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    if (busy) return;
    setError(null);
    if (reason.trim().length < 8) {
      setError(t('اكتب سبب الانتقال (8 أحرف على الأقل).', 'Write why (8 characters or more).'));
      return;
    }
    setBusy(true);
    try {
      await api.signInAs({
        username: target.username,
        password,
        reason: reason.trim(),
      });
      await onSwitched();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.text(lang) : String(cause));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open
      title={`${t('الدخول بحساب', 'Sign in as')} — ${target.username}`}
      onClose={onClose}
      footer={
        <>
          <button className="btn btn-ghost" onClick={onClose} disabled={busy}>
            {t('إلغاء', 'Cancel')}
          </button>
          <button className="btn btn-primary" onClick={() => void submit()} disabled={busy || !password}>
            <LogIn size={15} /> {busy ? t('جارٍ الانتقال…', 'Switching…') : t('انتقل إلى هذا الحساب', 'Switch to this account')}
          </button>
        </>
      }
    >
      <div className="space-y-2.5">
        <p className="rounded-lg px-3 py-2 text-[11px]" style={{ background: 'var(--brand-soft)', color: 'var(--brand)' }}>
          {t(
            'هذا ليس تصعيداً للصلاحيات: الجلسة الجديدة تحمل صلاحيات الحساب الهدف وحده، ويُسجَّل دخولك بالنيابة في سجل التدقيق.',
            'This is not a privilege escalation: the new session carries the target’s permissions only, and the switch is written to the audit trail.',
          )}
        </p>
        <Field label={t('كلمة مرور ذلك الحساب', 'That account’s password')}>
          <input
            className="input"
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            dir="ltr"
            autoComplete="current-password"
          />
        </Field>
        <Field label={t('سبب الانتقال (سجل التدقيق)', 'Why (audit trail)')}>
          <input className="input" value={reason} onChange={(event) => setReason(event.target.value)} />
        </Field>
        {error && (
          <p className="flex items-start gap-2 text-[11.5px]" style={{ color: 'var(--fail)' }}>
            <ShieldAlert size={13} className="mt-0.5 shrink-0" /> {error}
          </p>
        )}
      </div>
    </Modal>
  );
}
