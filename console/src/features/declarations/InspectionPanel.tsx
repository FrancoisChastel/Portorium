import { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router';
import { useCan, useSignedIn } from '../../auth/SessionProvider';
import { Icon } from '../../components/ui/Icon';
import { InspectionStatus } from '../../components/ui/InspectionStatus';
import { ProblemView } from '../../components/ui/StateViews';
import { Waited } from '../../components/ui/Waited';
import { formatDateTime } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { nameOf } from '../people';
import { cameFromWaitingList } from './arrival';
import { OpenDialog } from './OpenDialog';
import { useResumeInspection } from './queries';
import type { DeclarationInspection, DeclarationRead } from './types';

/** Whether the person reading drafts the inspection, and otherwise who does, by name. */
function useOwner(): (owner: string | null) => { readonly mine: boolean; readonly who: string } {
  const { t } = useI18n();
  const { subject } = useSignedIn();
  return (owner) => {
    if (owner === null) {
      return { mine: false, who: t('inspection.someone') };
    }
    return { mine: owner === subject, who: nameOf(owner) ?? owner };
  };
}

/** Where the declaration's inspection stands, and on which version, in a sentence. */
export function InspectionPanel({ inspection }: { inspection: DeclarationInspection }) {
  const { t, lang } = useI18n();
  const ownerOf = useOwner();
  const canRecord = useCan('outcomes:record');
  const { mine, who } = ownerOf(inspection.owner);
  const version = inspection.declaration_version ?? 0;
  let sentence;
  switch (inspection.status) {
    case 'none':
      sentence = <p>{t('inspection.none')}</p>;
      break;
    case 'waiting':
      sentence = (
        <p>
          {t('inspection.waiting', { since: inspection.waiting_since ? formatDateTime(lang, inspection.waiting_since) : '—' })}{' '}
          {inspection.waiting_since ? (
            <span className="muted">
              (<Waited since={inspection.waiting_since} />)
            </span>
          ) : null}
          {inspection.report_id ? <> {t('inspection.earlierReport', { version })}</> : null}
        </p>
      );
      break;
    case 'open':
      sentence = <p>{mine ? t('inspection.open.mine', { version }) : t('inspection.open.other', { who, version })}</p>;
      break;
    case 'paused':
      sentence = <p>{mine ? t('inspection.paused.mine', { version }) : t('inspection.paused.other', { who, version })}</p>;
      break;
    case 'pending_external':
      sentence = <p>{mine ? t('inspection.pending.mine', { version }) : t('inspection.pending.other', { who, version })}</p>;
      break;
    case 'signed':
      sentence = <p>{t('inspection.signed', { version })}</p>;
      break;
  }
  return (
    <section className="card inspection" aria-labelledby="inspection-heading">
      <div className="inspection__head">
        <h2 className="card-title" id="inspection-heading">
          {t('inspection.title')}
        </h2>
        <InspectionStatus status={inspection.status} />
      </div>
      {sentence}
      {inspection.report_id ? (
        <p className="inspection__report">
          {t('inspection.report')} <code>{inspection.report_id}</code>
        </p>
      ) : null}
      {canRecord && inspection.status === 'waiting' ? (
        <p className="inspection__hint">
          {t('inspection.directHint')} <Link to="/">{t('inspection.backToStartNext')}</Link>
        </p>
      ) : null}
      {canRecord && inspection.status === 'none' ? <p className="inspection__hint">{t('inspection.noneHint')}</p> : null}
    </section>
  );
}

/**
 * The officer's one action on a declaration, in the instruction: inspect it (with a reason, as it
 * is not "start next"), continue their inspection, or resume it. Nothing for anyone else, nor on
 * someone else's inspection. Inspecting it now is the page's main action only for a declaration
 * that waits and that the person looked up; for one nothing sends to control, or one picked from
 * the waiting list, whose oldest "start next" serves, it is a lesser one.
 */
export function InspectionAction({ read }: { read: DeclarationRead }) {
  const { t } = useI18n();
  const { subject } = useSignedIn();
  const canRecord = useCan('outcomes:record');
  const navigate = useNavigate();
  const location = useLocation();
  const resume = useResumeInspection();
  const [opening, setOpening] = useState(false);
  const inspection = read.inspection;
  const latest = read.versions[0];
  if (!canRecord || !inspection || !latest) {
    return null;
  }
  const { status, inspection_id: inspectionId } = inspection;
  const mine = inspection.owner === subject;

  if (status === 'waiting' || status === 'none') {
    const main = status === 'waiting' && !cameFromWaitingList(location.state);
    return (
      <>
        <button
          type="button"
          className={main ? 'button button--primary' : 'button button--secondary'}
          onClick={() => setOpening(true)}
        >
          {t('action.inspect')}
          <Icon name="arrowRight" />
        </button>
        <OpenDialog
          open={opening}
          onClose={() => setOpening(false)}
          decisionId={latest.decision.id}
          declarationId={read.declaration_id}
        />
      </>
    );
  }
  if (!mine || inspectionId === null) {
    return null;
  }
  if (status === 'open') {
    return (
      <Link className="button button--primary" to={`/inspections/${inspectionId}`}>
        {t('action.continue')}
        <Icon name="arrowRight" />
      </Link>
    );
  }
  if (status === 'paused' || status === 'pending_external') {
    return (
      <div className="instruction__resume">
        <button
          type="button"
          className="button button--primary"
          disabled={resume.isPending}
          onClick={() =>
            resume.mutate(inspectionId, { onSuccess: () => void navigate(`/inspections/${inspectionId}`) })
          }
        >
          <Icon name="play" />
          {resume.isPending ? t('action.resuming') : t('action.resume')}
        </button>
        {resume.isError ? <ProblemView error={resume.error} /> : null}
      </div>
    );
  }
  return null;
}
