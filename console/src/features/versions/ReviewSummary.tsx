import { useEffect, useRef } from 'react';
import { useCan, useSignedIn } from '../../auth/SessionProvider';
import { Icon } from '../../components/ui/Icon';
import { formatDateTime, type MessageKey } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { statusOf, type TaxonomyVersion, type VersionStatus } from '../../lib/taxonomy';
import { personLabel } from '../people';
import type { Review } from '../taxonomy/queries';

const DONE: Readonly<Record<Review['decision'], MessageKey>> = {
  approve: 'review.done.approved',
  reject: 'review.done.rejected',
  withdraw: 'review.done.withdrawn',
};

interface ReviewSummaryProps {
  readonly version: TaxonomyVersion;
  /** The decision just taken on this page, announced here and given the focus. */
  readonly outcome: Review['decision'] | null;
}

/** Where a version stands, said for the person reading: written by whom, reviewed by whom. */
export function ReviewSummary({ version, outcome }: ReviewSummaryProps) {
  const { t, lang } = useI18n();
  const person = useSignedIn();
  const canApprove = useCan('taxonomy:approve');
  const heading = useRef<HTMLHeadingElement>(null);
  const status = statusOf(version.status);
  const isAuthor = version.created_by === person.subject;
  const withdrawn = status === 'rejected' && version.reviewed_by === version.created_by;

  useEffect(() => {
    if (outcome !== null) {
      heading.current?.focus();
    }
  }, [outcome, status]);

  const names = {
    author: personLabel(version.created_by),
    reviewer: version.reviewed_by ? personLabel(version.reviewed_by) : '—',
    written: formatDateTime(lang, version.created_at),
    date: version.reviewed_at ? formatDateTime(lang, version.reviewed_at) : '—',
  };

  return (
    <section className={`review review--${status}`} aria-labelledby="review-heading">
      {outcome !== null ? (
        <p className="review__outcome" role="status">
          <Icon name="check" />
          {t(DONE[outcome], { version: version.version })}
        </p>
      ) : null}
      <h2 className="review__title" id="review-heading" tabIndex={-1} ref={heading}>
        {t(titleKey(status, { isAuthor, canApprove, withdrawn }))}
      </h2>
      <p>{t(bodyKey(status, withdrawn), names)}</p>
      {version.review_comment ? (
        <blockquote className="review__comment">
          <span className="label">{t(withdrawn ? 'review.reason' : 'review.comment')}</span>
          <p>{version.review_comment}</p>
        </blockquote>
      ) : null}
      {status === 'draft' && isAuthor ? (
        <p className="review__note">
          <Icon name="shield" />
          {t('review.ownDraft')}
        </p>
      ) : null}
      {status === 'draft' && !isAuthor && !canApprove ? <p className="review__note">{t('review.noPermission')}</p> : null}
    </section>
  );
}

function titleKey(
  status: VersionStatus,
  who: { isAuthor: boolean; canApprove: boolean; withdrawn: boolean },
): MessageKey {
  switch (status) {
    case 'draft':
      if (who.isAuthor) {
        return 'review.draft.title.author';
      }
      return who.canApprove ? 'review.draft.title.reviewer' : 'review.draft.title';
    case 'active':
      return 'review.active.title';
    case 'superseded':
      return 'review.superseded.title';
    case 'rejected':
      return who.withdrawn ? 'review.withdrawn.title' : 'review.rejected.title';
  }
}

function bodyKey(status: VersionStatus, withdrawn: boolean): MessageKey {
  if (withdrawn) {
    return 'review.withdrawn.body';
  }
  return `review.${status}.body`;
}
