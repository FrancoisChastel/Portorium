/** The browser's state lives in the URL, so a view can be shared and the back button works. */
export const PARAM = { category: 'category', query: 'q', type: 'type' } as const;

export type ParamChanges = Readonly<Partial<Record<(typeof PARAM)[keyof typeof PARAM], string | null>>>;

/** `search` with `changes` applied: a value sets a parameter, null removes it. */
export function withParams(search: URLSearchParams, changes: ParamChanges): string {
  const next = new URLSearchParams(search);
  for (const [name, value] of Object.entries(changes)) {
    if (value === null || value === undefined || value === '') {
      next.delete(name);
    } else {
      next.set(name, value);
    }
  }
  const text = next.toString();
  return text ? `?${text}` : '';
}

/**
 * Navigation state that asks the detail panel to take the focus. From the list, only when
 * the list and the detail are stacked (the detail is then below, out of sight); from a link
 * elsewhere on the page, always.
 */
export const FOCUS_IF_STACKED = { focusDetail: 'if-stacked' } as const;
export const FOCUS_ALWAYS = { focusDetail: 'always' } as const;

export function shouldFocusDetail(state: unknown): boolean {
  if (typeof state !== 'object' || state === null || !('focusDetail' in state)) {
    return false;
  }
  if (state.focusDetail === 'always') {
    return true;
  }
  return state.focusDetail === 'if-stacked' && (window.matchMedia?.('(max-width: 959px)').matches ?? false);
}
