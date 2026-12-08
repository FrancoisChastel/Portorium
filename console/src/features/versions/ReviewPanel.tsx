import { useEffect, useRef, useState } from 'react';
import { useCan, useSignedIn } from '../../auth/SessionProvider';
import { Icon } from '../../components/ui/Icon';
import { ProblemView } from '../../components/ui/StateViews';
import { formatDateTime } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { statusOf, type TaxonomyVersion, type VersionStatus } from '../../lib/taxonomy';
import { useReviewTaxonomy, type Review } from '../taxonomy/queries';

const TITLE = {
  draft: 'review.draft.title',
  active: 'review.active.title',
  superseded: 'review.superseded.title',
  rejected: 'review.rejected.title',
} as const;

/** The heading says what the version means for this person, not only its status. */
function titleKey(status: VersionStatus, isAuthor: boolean, canApprove: boolean) {
  if (status !== 'draft') {
    return TITLE[status];
  }
  if (isAuthor) {
    return 'review.draft.title.author' as const;
  }
  return canApprove ? ('review.draft.title.reviewer' as const) : TITLE.draft;
}

/**
 * Where a version stands, and for a draft, the review: approve, or reject with a reason.
 * The author is told why they cannot approve; the API refuses it anyway.
 */
export function ReviewPanel({ version }: { version: TaxonomyVersion }) {
  const { t, lang } = useI18n();
  const person = useSignedIn();
  const canApprove = useCan('taxonomy:approve');
  const status = statusOf(version.status);
  const heading = useRef<HTMLHeadingElement>(null);
  // Held here, not in the form: a successful review turns the draft into another status and
  // removes the form, and the outcome must still be announced.
  const review = useReviewTaxonomy(version.version);
  const outcome = review.isSuccess ? review.variables.decision : null;
  const isAuthor = version.created_by === person.subject;

  useEffect(() => {
    if (outcome !== null) {
      heading.current?.focus();
    }
  }, [outcome, status]);

  const written = { author: version.created_by, date: formatDateTime(lang, version.created_at) };
  const reviewed = {
    reviewer: version.reviewed_by ?? '—',
    date: version.reviewed_at ? formatDateTime(lang, version.reviewed_at) : '—',
  };

  return (
    <section className={`review review--${status}`} aria-labelledby="review-heading">
      <div className="review__text">
        {outcome !== null ? (
          <p className="review__outcome" role="status">
            <Icon name="check" />
            {t(outcome === 'approve' ? 'review.done.approved' : 'review.done.rejected', { version: version.version })}
          </p>
        ) : null}
        <h2 className="review__title" id="review-heading" tabIndex={-1} ref={heading}>
          {t(titleKey(status, isAuthor, canApprove))}
        </h2>
        <StatusText status={status} written={written} reviewed={reviewed} />
        {version.review_comment ? (
          <blockquote className="review__comment">
            <span className="label">{t('review.comment')}</span>
            <p>{version.review_comment}</p>
          </blockquote>
        ) : null}
        {status === 'draft' && isAuthor ? (
          <p className="review__note">
            <Icon name="shield" />
            {t('review.ownDraft')}
          </p>
        ) : null}
        {status === 'draft' && !isAuthor && !canApprove ? (
          <p className="review__note">{t('review.noPermission')}</p>
        ) : null}
      </div>
      {status === 'draft' && canApprove && !isAuthor ? (
        <ReviewForm version={version.version} review={review} />
      ) : null}
    </section>
  );
}

function StatusText({
  status,
  written,
  reviewed,
}: {
  status: VersionStatus;
  written: { author: string; date: string };
  reviewed: { reviewer: string; date: string };
}) {
  const { t } = useI18n();
  switch (status) {
    case 'draft':
      return <p>{t('review.draft.body', written)}</p>;
    case 'active':
      return <p>{t('review.active.body', { ...reviewed, ...written })}</p>;
    case 'superseded':
      return <p>{t('review.superseded.body', { ...reviewed, ...written })}</p>;
    case 'rejected':
      return <p>{t('review.rejected.body', { ...reviewed, ...written })}</p>;
  }
}

function ReviewForm({ version, review }: { version: number; review: ReturnType<typeof useReviewTaxonomy> }) {
  const { t } = useI18n();
  const [comment, setComment] = useState('');
  const [missingReason, setMissingReason] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);

  const decide = (decision: Review['decision']) => {
    const text = comment.trim();
    if (decision === 'reject' && text === '') {
      setMissingReason(true);
      field.current?.focus();
      return;
    }
    setMissingReason(false);
    review.mutate({ decision, comment: text });
  };

  return (
    <form className="review__form" onSubmit={(event) => event.preventDefault()} noValidate>
      <div className="field">
        <label className="field__label" htmlFor="review-comment">
          {t('review.form.comment')}
        </label>
        <textarea
          id="review-comment"
          ref={field}
          className="textarea"
          value={comment}
          maxLength={2000}
          onChange={(event) => setComment(event.target.value)}
          aria-invalid={missingReason}
          aria-describedby={missingReason ? 'review-comment-error review-comment-help' : 'review-comment-help'}
        />
        <p className="field__help" id="review-comment-help">
          {t('review.form.help')}
        </p>
        {missingReason ? (
          <p className="field__error" id="review-comment-error">
            <Icon name="alert" />
            {t('review.form.reasonNeeded')}
          </p>
        ) : null}
      </div>
      {review.isError ? <ProblemView error={review.error} /> : null}
      <div className="actions">
        <button type="button" className="button button--primary" disabled={review.isPending} onClick={() => decide('approve')}>
          <Icon name="check" />
          {t('review.form.approve', { version })}
        </button>
        <button type="button" className="button button--secondary" disabled={review.isPending} onClick={() => decide('reject')}>
          <Icon name="ban" />
          {t('review.form.reject')}
        </button>
      </div>
      <p className="review__consequence">{t('review.form.consequence', { version })}</p>
    </form>
  );
}
