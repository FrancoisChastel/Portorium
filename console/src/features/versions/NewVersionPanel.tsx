import { useEffect, useRef, useState, type FormEvent } from 'react';
import { ApiProblem } from '../../api/problems';
import { Icon } from '../../components/ui/Icon';
import { ProblemView } from '../../components/ui/StateViews';
import { useI18n } from '../../i18n/I18nProvider';
import type { TaxonomyDocument } from '../../lib/taxonomy';
import { useCreateTaxonomy } from '../taxonomy/queries';

interface NewVersionPanelProps {
  readonly id: string;
  readonly onCancel: () => void;
  readonly onCreated: (version: number) => void;
}

/** Upload a findings list as JSON. It becomes a draft that someone else must approve. */
export function NewVersionPanel({ id, onCancel, onCreated }: NewVersionPanelProps) {
  const { t } = useI18n();
  const [file, setFile] = useState<File | null>(null);
  const [unreadable, setUnreadable] = useState(false);
  const creating = useCreateTaxonomy();
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    heading.current?.focus();
  }, []);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!file) {
      return;
    }
    setUnreadable(false);
    let document: TaxonomyDocument;
    try {
      document = JSON.parse(await file.text()) as TaxonomyDocument;
    } catch {
      setUnreadable(true);
      return;
    }
    creating.mutate(document, { onSuccess: (created) => onCreated(created.version) });
  };

  return (
    <section className="card panel" id={id} aria-labelledby={`${id}-title`}>
      <h2 className="section-title" id={`${id}-title`} tabIndex={-1} ref={heading}>
        {t('upload.title')}
      </h2>
      <p className="panel__lede">{t('upload.lede')}</p>
      <form className="panel__form" onSubmit={(event) => void submit(event)} noValidate>
        <div className="field">
          <p className="field__label" id={`${id}-label`}>
            {t('upload.file')}
          </p>
          <div className="file-picker">
            {/* The browser's own button cannot be translated; this label opens the same picker. */}
            <input
              id={`${id}-file`}
              className="file-picker__input"
              type="file"
              accept=".json,application/json"
              aria-labelledby={`${id}-label`}
              aria-describedby={`${id}-chosen ${id}-help`}
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null);
                setUnreadable(false);
                creating.reset();
              }}
            />
            <label htmlFor={`${id}-file`} className="button button--secondary file-picker__button">
              <Icon name="doc" />
              {t('upload.choose')}
            </label>
            <span className="file-picker__chosen" id={`${id}-chosen`} aria-live="polite">
              {file ? file.name : t('upload.none')}
            </span>
          </div>
          <p className="field__help" id={`${id}-help`}>
            {t('upload.help')}
          </p>
        </div>
        {unreadable ? (
          <p className="notice notice--bad" role="alert">
            <Icon name="alert" />
            {t('upload.notJson')}
          </p>
        ) : null}
        {creating.isError ? <UploadProblems error={creating.error} /> : null}
        <div className="actions">
          <button type="submit" className="button button--primary" disabled={!file || creating.isPending}>
            <Icon name="upload" />
            {creating.isPending ? t('upload.submitting') : t('upload.submit')}
          </button>
          <button type="button" className="button button--secondary" onClick={onCancel}>
            {t('action.cancel')}
          </button>
        </div>
      </form>
    </section>
  );
}

/** A 422 as a list of problems, each saying where; anything else in plain words. */
function UploadProblems({ error }: { error: unknown }) {
  const { t, tp } = useI18n();
  const heading = useRef<HTMLHeadingElement>(null);
  const invalid = error instanceof ApiProblem && error.code === 'invalid_request' && error.details.length > 0;

  useEffect(() => {
    heading.current?.focus();
  }, [error]);

  if (!invalid) {
    return <ProblemView error={error} />;
  }
  return (
    <div className="problems" role="alert">
      <h3 className="problems__title" tabIndex={-1} ref={heading}>
        <Icon name="alert" />
        {tp('upload.problems', error.details.length)}
      </h3>
      <p className="problems__note">{t('upload.problems.note')}</p>
      <ol className="problems__list">
        {error.details.map((detail, index) => (
          <li key={index}>
            {detail.path ? <code className="problems__path">{detail.path}</code> : null}
            <span>{detail.message}</span>
          </li>
        ))}
      </ol>
    </div>
  );
}
