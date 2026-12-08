import type { ReactNode } from 'react';
import { isTransient } from '../../api/problems';
import { useT } from '../../i18n/I18nProvider';
import { Icon } from './Icon';
import { problemKey, requestIdOf } from './problemText';

/** Shown while data loads. Announced politely, once. */
export function Loading({ label }: { label: string }) {
  return (
    <div className="state state--loading" role="status">
      <span className="state__spinner" aria-hidden="true" />
      <span>{label}</span>
    </div>
  );
}

export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="state state--empty">
      <h2 className="state__title">{title}</h2>
      {children ? <div className="state__body">{children}</div> : null}
      {action ? <div className="state__action">{action}</div> : null}
    </div>
  );
}

/**
 * A failed request, in plain words, with a reference for support, and a way to try again when
 * that may help: not after a refusal such as a 403.
 */
interface ProblemViewProps {
  readonly error: unknown;
  readonly onRetry?: () => void;
  readonly title?: string;
  /** Overrides the words chosen from the error, for problems the console finds itself. */
  readonly message?: string;
}

export function ProblemView({ error, onRetry, title, message }: ProblemViewProps) {
  const t = useT();
  const reference = requestIdOf(error);
  return (
    <div className="state state--problem" role="alert">
      <h2 className="state__title">
        <Icon name="alert" />
        {title ?? t('problem.title')}
      </h2>
      <p className="state__body">{message ?? t(problemKey(error))}</p>
      {reference ? (
        <p className="state__reference">
          {t('problem.reference')} <code>{reference}</code>
        </p>
      ) : null}
      {onRetry && isTransient(error) ? (
        <div className="state__action">
          <button type="button" className="button button--secondary" onClick={onRetry}>
            {t('action.retry')}
          </button>
        </div>
      ) : null}
    </div>
  );
}
