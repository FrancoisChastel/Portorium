import type { Role } from '../auth/permissions';
import type { MessageKey } from '../i18n/catalogue';

/**
 * The people of the development sign-in page. All of them are fictional. Their subjects are
 * also shown with their names where the API names someone, as in "A. Novak (admin-a)". They are
 * the people of the development seed (`scripts/seed_api.py`), each with the one role they hold
 * there; a test on the API side keeps the two lists in step.
 */
export interface Person {
  readonly subject: string;
  readonly name: string;
  readonly role: Role;
  readonly duty: MessageKey;
}

export const PEOPLE: readonly Person[] = [
  { subject: 'admin-a', name: 'A. Novak', role: 'risk_admin', duty: 'signIn.duty.riskAdmin' },
  { subject: 'admin-b', name: 'B. Silva', role: 'risk_admin', duty: 'signIn.duty.riskAdmin' },
  { subject: 'officer-m', name: 'M. Okafor', role: 'verifier', duty: 'signIn.duty.reader' },
  { subject: 'officer-n', name: 'N. Petrov', role: 'verifier', duty: 'signIn.duty.reader' },
  { subject: 'author-c', name: 'C. Mensah', role: 'rule_author', duty: 'signIn.duty.reader' },
  { subject: 'approver-d', name: 'D. Haddad', role: 'rule_approver', duty: 'signIn.duty.reader' },
  { subject: 'auditor-e', name: 'E. Dubois', role: 'auditor', duty: 'signIn.duty.reader' },
];

/** The name of a known person, or null: the API knows only subjects. */
export function nameOf(subject: string): string | null {
  return PEOPLE.find((person) => person.subject === subject)?.name ?? null;
}

/** "A. Novak (admin-a)" for a known person, the subject alone otherwise. */
export function personLabel(subject: string): string {
  const name = nameOf(subject);
  return name ? `${name} (${subject})` : subject;
}
