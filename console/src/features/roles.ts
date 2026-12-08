import type { Role } from '../auth/permissions';
import type { MessageKey } from '../i18n/catalogue';

/** How each role is named to people. */
export const ROLE_LABELS: Readonly<Record<Role, MessageKey>> = {
  integrator: 'role.integrator',
  verifier: 'role.verifier',
  rule_author: 'role.rule_author',
  rule_approver: 'role.rule_approver',
  risk_admin: 'role.risk_admin',
  auditor: 'role.auditor',
};

export function initialsOf(name: string): string {
  const letters = name
    .split(/[\s.]+/)
    .filter(Boolean)
    .map((part) => part[0]?.toUpperCase() ?? '');
  return letters.slice(0, 2).join('');
}
