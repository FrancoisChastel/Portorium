import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import { useCan } from '../../auth/SessionProvider';
import { CommandPalette } from './CommandPalette';

type OpenSearch = (query?: string) => void;

const SearchContext = createContext<OpenSearch | null>(null);

/** Whether the shortcut is ⌘K or Ctrl+K on this computer. */
export function isApple(): boolean {
  return /Mac|iPhone|iPad/.test(navigator.userAgent);
}

function isShortcut(event: KeyboardEvent): boolean {
  return (event.metaKey || event.ctrlKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === 'k';
}

/**
 * The search for declarations, reachable from every screen of the shell with ⌘K or Ctrl+K, or
 * from `useOpenSearch`. Only for people who may read decisions; the API checks it anyway.
 */
export function SearchProvider({ children }: { children: ReactNode }) {
  const allowed = useCan('decisions:read');
  const [open, setOpen] = useState(false);
  const [initial, setInitial] = useState('');

  const openSearch = useCallback((query = '') => {
    setInitial(query);
    setOpen(true);
  }, []);
  const close = useCallback(() => setOpen(false), []);

  useEffect(() => {
    if (!allowed) {
      return undefined;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      // Another dialog keeps the keyboard; the shortcut does not open a second one over it.
      const otherDialog = document.querySelector('dialog[open]:not(.palette)');
      if (isShortcut(event) && otherDialog === null) {
        event.preventDefault();
        openSearch();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [allowed, openSearch]);

  return (
    <SearchContext.Provider value={allowed ? openSearch : null}>
      {children}
      {allowed ? <CommandPalette open={open} initial={initial} onClose={close} /> : null}
    </SearchContext.Provider>
  );
}

/** Opens the search, with `query` already typed; null for someone who may not search. */
export function useOpenSearch(): OpenSearch | null {
  return useContext(SearchContext);
}
