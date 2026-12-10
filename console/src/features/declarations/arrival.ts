/**
 * How a person arrived at a declaration. From a row of the waiting list they are browsing what
 * "start next" serves in turn, so inspecting that one now is the lesser action; having looked it
 * up (search, quick look, a link or its address), they came to open it.
 */
const WAITING_LIST = 'waiting-list';

export const FROM_WAITING_LIST = { via: WAITING_LIST } as const;

export function cameFromWaitingList(state: unknown): boolean {
  return typeof state === 'object' && state !== null && 'via' in state && state.via === WAITING_LIST;
}
