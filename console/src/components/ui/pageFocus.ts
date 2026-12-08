/**
 * After a navigation, the new page's heading takes the focus, so a screen reader announces the
 * page and keyboard use starts there. The page may still be loading when the navigation ends,
 * so the request waits until a heading appears.
 */
let requested = false;

export function requestPageFocus(): void {
  requested = true;
}

/** Whether a focus request is pending; taking it clears it. */
export function takePageFocusRequest(): boolean {
  const pending = requested;
  requested = false;
  return pending;
}
