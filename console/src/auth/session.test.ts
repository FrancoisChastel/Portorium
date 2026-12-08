import { describe, expect, it } from 'vitest';
import { clearSession, readSession, writeSession, type Session } from './session';

const session: Session = {
  token: 'token',
  expiresAt: '2026-12-08T18:00:00Z',
  subject: 'admin-b',
  name: 'B. Silva',
  roles: ['risk_admin'],
};

describe('the session', () => {
  it('is kept in sessionStorage only', () => {
    writeSession(session);

    expect(readSession(new Date('2026-12-08T10:00:00Z'))).toEqual(session);
    expect(window.localStorage.length).toBe(0);
  });

  it('is dropped once expired', () => {
    writeSession(session);

    expect(readSession(new Date('2026-12-08T18:00:01Z'))).toBeNull();
    expect(window.sessionStorage.getItem('portorium.session')).toBeNull();
  });

  it('is dropped when what is stored cannot be read', () => {
    window.sessionStorage.setItem('portorium.session', '{"token": 1}');

    expect(readSession()).toBeNull();
    clearSession();
    expect(window.sessionStorage.length).toBe(0);
  });
});
