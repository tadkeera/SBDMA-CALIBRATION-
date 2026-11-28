'use client';

import { PasswordChangeGate } from '@/components/PasswordChangeGate';

/**
 * The dedicated forced-password screen — `/set-password`.
 *
 * Release 2.5.0 asks for a route of its own rather than a panel that appears in place of the
 * dashboard, and there are two reasons beyond the wording of the request:
 *
 * 1. **It is a route, so it can be named.** A person arriving from an administrator's
 *    "your account is ready" message can be sent to a URL; a conditional overlay has no
 *    address and cannot be bookmarked, linked or tested.
 * 2. **It is the only thing that renders.** `Shell` refuses every other path while
 *    `must_change_password` is set and redirects here, and the server refuses every API but
 *    identity and the change itself, so the browser and the server agree about the gate
 *    instead of one of them being decorative.
 *
 * The form is the existing `PasswordChangeGate`, unmoved: it already carries the rule text,
 * the reason field the audit trail requires, and the sign-out escape.
 */
export default function SetPasswordPage() {
  return <PasswordChangeGate />;
}
