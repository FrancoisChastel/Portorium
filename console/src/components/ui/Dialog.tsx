import { useEffect, useRef, type ReactNode } from 'react';

interface DialogProps {
  readonly open: boolean;
  /** Called once the dialog has closed: by its own buttons, by Escape, or by a click outside. */
  readonly onClose: () => void;
  /**
   * Whether the focus goes back where it was when the dialog closes. A dialog that closes to go
   * to another page says no: that page's heading takes the focus instead.
   */
  readonly restoreFocus?: () => boolean;
  readonly labelledBy: string;
  readonly describedBy?: string;
  readonly className?: string;
  readonly children: ReactNode;
}

/**
 * A modal dialog on the native element: the page behind it is inert, Escape closes it, and the
 * focus moves to the element marked `data-autofocus` (or the first one that takes it) and goes
 * back where it was when it closes. Its content is rendered only while it is open, so it starts
 * afresh each time.
 */
export function Dialog({ open, onClose, restoreFocus, labelledBy, describedBy, className, children }: DialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const returnTo = useRef<HTMLElement | null>(null);
  const closed = useRef(onClose);
  closed.current = onClose;
  const restoring = useRef(restoreFocus);
  restoring.current = restoreFocus;
  /** Set while the dialog closes because its owner asked: the owner knows already. */
  const closingOnRequest = useRef(false);

  useEffect(() => {
    const element = dialog.current;
    if (!element) {
      return;
    }
    if (open && !element.open) {
      returnTo.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      element.showModal();
      element.querySelector<HTMLElement>('[data-autofocus]')?.focus();
    } else if (!open && element.open) {
      closingOnRequest.current = true;
      element.close();
      closingOnRequest.current = false;
    }
  }, [open]);

  useEffect(() => {
    const element = dialog.current;
    if (!element) {
      return undefined;
    }
    const onClosed = () => {
      if (!closingOnRequest.current) {
        closed.current();
      }
      const restore = restoring.current?.() ?? true;
      if (restore && returnTo.current?.isConnected) {
        returnTo.current.focus();
      }
    };
    // A click on the backdrop lands on the dialog itself, outside its content.
    const onClick = (event: MouseEvent) => {
      if (event.target === element) {
        element.close();
      }
    };
    element.addEventListener('close', onClosed);
    element.addEventListener('click', onClick);
    return () => {
      element.removeEventListener('close', onClosed);
      element.removeEventListener('click', onClick);
    };
  }, []);

  return (
    <dialog
      ref={dialog}
      className={className ? `dialog ${className}` : 'dialog'}
      aria-labelledby={labelledBy}
      aria-describedby={describedBy}
    >
      {open ? <div className="dialog__content">{children}</div> : null}
    </dialog>
  );
}
