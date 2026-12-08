import { useRef, useState } from 'react';
import { Icon } from '../../components/ui/Icon';
import { ProblemView } from '../../components/ui/StateViews';
import { useI18n } from '../../i18n/I18nProvider';
import type { Review, useReviewTaxonomy } from '../taxonomy/queries';

type ReviewMutation = ReturnType<typeof useReviewTaxonomy>;

/** Why the decision waits, when it does: the reviewer decides after reading what changed. */
export type Readiness = 'ready' | 'loading' | 'failed';

interface DecisionPanelProps {
  readonly version: number;
  readonly review: ReviewMutation;
  /** `review` approves or rejects someone else's draft; `withdraw` is for the draft's author. */
  readonly mode: 'review' | 'withdraw';
  readonly readiness: Readiness;
}

/** The decision on a draft, placed after the evidence. */
export function DecisionPanel({ version, review, mode, readiness }: DecisionPanelProps) {
  const { t } = useI18n();
  const [comment, setComment] = useState('');
  const [missingReason, setMissingReason] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const withdrawing = mode === 'withdraw';
  const ready = withdrawing || readiness === 'ready';

  const decide = (decision: Review['decision']) => {
    const text = comment.trim();
    if (decision !== 'approve' && text === '') {
      setMissingReason(true);
      field.current?.focus();
      return;
    }
    setMissingReason(false);
    review.mutate({ decision, comment: text });
  };

  const help = withdrawing ? 'decision.withdraw.help' : 'review.form.help';
  const reasonNeeded = withdrawing ? 'decision.withdraw.reasonNeeded' : 'review.form.reasonNeeded';
  return (
    <section className="card decision" aria-labelledby="decision-heading">
      <h2 className="section-title" id="decision-heading">
        {t(withdrawing ? 'decision.withdraw.title' : 'decision.title')}
      </h2>
      <p className="decision__lede">{t(withdrawing ? 'decision.withdraw.lede' : 'decision.lede')}</p>
      {!ready ? (
        <p className="notice notice--info" id="decision-wait">
          {t(readiness === 'loading' ? 'decision.wait.loading' : 'decision.wait.failed')}
        </p>
      ) : null}
      <form className="decision__form" onSubmit={(event) => event.preventDefault()} noValidate>
        <div className="field">
          <label className="field__label" htmlFor="review-comment">
            {t(withdrawing ? 'decision.withdraw.reason' : 'review.form.comment')}
          </label>
          <textarea
            id="review-comment"
            ref={field}
            className="textarea"
            value={comment}
            maxLength={2000}
            disabled={!ready}
            onChange={(event) => {
              setComment(event.target.value);
            }}
            aria-invalid={missingReason}
            aria-describedby={missingReason ? 'review-comment-error review-comment-help' : 'review-comment-help'}
          />
          <p className="field__help" id="review-comment-help">
            {t(help)}
          </p>
          {missingReason ? (
            <p className="field__error" id="review-comment-error">
              <Icon name="alert" />
              {t(reasonNeeded)}
            </p>
          ) : null}
        </div>
        {review.isError ? <ProblemView error={review.error} /> : null}
        <div className="actions">
          {withdrawing ? (
            <button type="button" className="button button--secondary" disabled={review.isPending} onClick={() => decide('withdraw')}>
              <Icon name="ban" />
              {t('decision.withdraw.submit')}
            </button>
          ) : (
            <>
              <button
                type="button"
                className="button button--primary"
                disabled={!ready || review.isPending}
                aria-describedby={ready ? undefined : 'decision-wait'}
                onClick={() => decide('approve')}
              >
                <Icon name="check" />
                {t('review.form.approve', { version })}
              </button>
              <button
                type="button"
                className="button button--secondary"
                disabled={!ready || review.isPending}
                aria-describedby={ready ? undefined : 'decision-wait'}
                onClick={() => decide('reject')}
              >
                <Icon name="ban" />
                {t('review.form.reject')}
              </button>
            </>
          )}
        </div>
        {withdrawing ? null : <p className="review__consequence">{t('review.form.consequence', { version })}</p>}
      </form>
    </section>
  );
}
