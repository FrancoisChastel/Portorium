import { useRef, useState, type KeyboardEvent, type MouseEvent } from 'react';
import { useNavigate } from 'react-router';
import { Dialog } from '../../components/ui/Dialog';
import { ChannelMark } from '../../components/ui/ChannelMark';
import { Icon } from '../../components/ui/Icon';
import { InspectionStatus } from '../../components/ui/InspectionStatus';
import { Said } from '../../components/ui/Said';
import { problemKey } from '../../components/ui/problemText';
import { useI18n } from '../../i18n/I18nProvider';
import { declarationPath, isIdentifierPrefix } from '../../lib/identifiers';
import { useDebounced } from '../../lib/useDebounced';
import { useDeclarationSearch } from '../declarations/queries';
import { useWords } from '../labels/queries';
import { Peek } from './Peek';
import './search.css';

const TYPING_PAUSE_MS = 200;
const PEEK_PAUSE_MS = 120;

interface CommandPaletteProps {
  readonly open: boolean;
  readonly initial: string;
  readonly onClose: () => void;
}

/** Find a declaration by its number, keyboard first, and peek at it without leaving the page. */
export function CommandPalette({ open, initial, onClose }: CommandPaletteProps) {
  const navigate = useNavigate();
  // Opening a declaration leaves the page: its heading takes the focus, not the search button.
  const leaving = useRef(false);
  const go = (declarationId: string) => {
    leaving.current = true;
    onClose();
    void navigate(declarationPath(declarationId));
  };
  return (
    <Dialog
      open={open}
      onClose={onClose}
      restoreFocus={() => {
        const back = !leaving.current;
        leaving.current = false;
        return back;
      }}
      labelledBy="palette-title"
      className="palette"
    >
      <PaletteBody initial={initial} go={go} />
    </Dialog>
  );
}

function optionId(declarationId: string): string {
  return `found-${declarationId}`;
}

function PaletteBody({ initial, go }: { initial: string; go: (declarationId: string) => void }) {
  const { t, tp } = useI18n();
  const words = useWords();
  const [text, setText] = useState(initial);
  const [chosen, setChosen] = useState<string | null>(null);
  const typed = useDebounced(text.trim(), TYPING_PAUSE_MS);
  const valid = typed === '' || isIdentifierPrefix(typed);
  const search = useDeclarationSearch(valid ? typed : '');
  const items = valid && typed !== '' ? (search.data?.items ?? []) : [];
  const total = search.data?.total ?? items.length;
  // While what is typed and what is shown differ, the results shown are the last query's: they
  // stay in view, but are neither announced nor opened.
  const settling = valid && (text.trim() !== typed || search.isPlaceholderData || (search.isPending && typed !== ''));
  const active = items.find((item) => item.declaration_id === chosen) ?? items[0] ?? null;
  const peeked = useDebounced(active?.declaration_id ?? null, PEEK_PAUSE_MS);

  const move = (step: number) => {
    if (items.length === 0) {
      return;
    }
    const index = active ? items.indexOf(active) : -1;
    const next = items[(index + step + items.length) % items.length];
    setChosen(next?.declaration_id ?? null);
  };

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.nativeEvent.isComposing) {
      return;
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      move(event.key === 'ArrowDown' ? 1 : -1);
    } else if (event.key === 'Enter') {
      event.preventDefault();
      if (active && !settling) {
        go(active.declaration_id);
      }
    }
  };

  /** The declaration of the option under the pointer, if any: the options share one handler. */
  const pointed = (event: MouseEvent<HTMLElement>): string | undefined =>
    (event.target as HTMLElement).closest<HTMLElement>('[data-declaration]')?.dataset.declaration;

  const onPick = (event: MouseEvent<HTMLElement>) => {
    const picked = pointed(event);
    if (picked) {
      go(picked);
    }
  };

  const onPoint = (event: MouseEvent<HTMLElement>) => {
    const over = pointed(event);
    if (over && over !== active?.declaration_id) {
      setChosen(over);
    }
  };

  const status = (() => {
    if (!valid) {
      return t('search.invalid');
    }
    if (typed === '') {
      return t('search.idle');
    }
    if (search.isError) {
      return t(problemKey(search.error));
    }
    if (settling) {
      return t('search.searching');
    }
    if (items.length === 0) {
      return t('search.none', { query: typed });
    }
    return total > items.length ? t('search.more', { shown: items.length, total }) : tp('search.found', items.length);
  })();

  return (
    <div className="palette__frame">
      <form className="palette__form" role="search" onSubmit={(event) => event.preventDefault()}>
        <h2 className="palette__title" id="palette-title">
          {t('search.title')}
        </h2>
        <label className="palette__field">
          <span className="visually-hidden">{t('search.label')}</span>
          <Icon name="search" />
          <input
            className="palette__input"
            type="text"
            role="combobox"
            aria-expanded={items.length > 0}
            aria-controls="palette-results"
            aria-autocomplete="list"
            aria-activedescendant={active ? optionId(active.declaration_id) : undefined}
            aria-describedby="palette-status palette-keys"
            autoComplete="off"
            spellCheck={false}
            placeholder={t('search.placeholder')}
            value={text}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={onKeyDown}
            data-autofocus=""
          />
        </label>
      </form>
      <div className="palette__body">
        <div className="palette__results">
          <p className="palette__status" id="palette-status" role="status">
            {status}
          </p>
          <div
            className="palette__list"
            id="palette-results"
            role="listbox"
            aria-label={t('search.results')}
            aria-busy={settling}
            tabIndex={-1}
            onClick={onPick}
            onMouseMove={onPoint}
            onKeyDown={onKeyDown}
          >
            {items.map((item) => (
              <div
                key={item.declaration_id}
                id={optionId(item.declaration_id)}
                role="option"
                aria-selected={item === active}
                className="found"
                data-declaration={item.declaration_id}
              >
                <span className="found__id mono">{item.declaration_id}</span>
                <span className="found__do">
                  <Said said={words.headline(item.channel, item.control_type, item.channel_rank)} />
                </span>
                <span className="found__marks">
                  <ChannelMark rank={item.channel_rank} name={words.channel(item.channel)} />
                  {item.inspection_status ? <InspectionStatus status={item.inspection_status} /> : null}
                </span>
              </div>
            ))}
          </div>
        </div>
        {peeked ? <Peek declarationId={peeked} onOpen={go} /> : <PeekHint />}
      </div>
      <p className="palette__keys" id="palette-keys">
        <span>
          <kbd>↑</kbd> <kbd>↓</kbd> {t('search.keys.move')}
        </span>
        <span>
          <kbd>↵</kbd> {t('search.keys.open')}
        </span>
        <span>
          <kbd>Esc</kbd> {t('search.keys.close')}
        </span>
      </p>
    </div>
  );
}

function PeekHint() {
  const { t } = useI18n();
  return (
    <aside className="peek peek--hint" aria-label={t('peek.label')}>
      <Icon name="eye" />
      <p>{t('peek.hint')}</p>
    </aside>
  );
}
