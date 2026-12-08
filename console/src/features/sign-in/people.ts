import type { Role } from '../../auth/permissions';
import type { MessageKey } from '../../i18n/catalogue';

/** The people of the development sign-in page. All of them are fictional. */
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
  { subject: 'author-c', name: 'C. Mensah', role: 'rule_author', duty: 'signIn.duty.reader' },
  { subject: 'auditor-e', name: 'E. Dubois', role: 'auditor', duty: 'signIn.duty.reader' },
];
