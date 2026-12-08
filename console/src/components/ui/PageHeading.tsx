import { useEffect, useRef, type ReactNode } from 'react';
import { takePageFocusRequest } from './pageFocus';

/** The page's h1. It takes the focus when it appears after a navigation (see pageFocus). */
export function PageHeading({ children, id }: { children: ReactNode; id?: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (takePageFocusRequest()) {
      heading.current?.focus();
    }
  }, []);
  return (
    <h1 className="page-heading" id={id} tabIndex={-1} data-page-heading="" ref={heading}>
      {children}
    </h1>
  );
}
