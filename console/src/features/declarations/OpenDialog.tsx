import { useRef, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router';
import { ApiProblem } from '../../api/problems';
import { Dialog } from '../../components/ui/Dialog';
import { Icon } from '../../components/ui/Icon';
import { ProblemView } from '../../components/ui/StateViews';
import type { MessageKey } from '../../i18n/catalogue';
import { useT } from '../../i18n/I18nProvider';
import { useOpenInspection, type OpeningReason } from './queries';

const REASONS: readonly { readonly value: OpeningReason; readonly label: MessageKey; readonly help?: MessageKey }[] = [
  { value: 'declarant_present', label: 'open.reason.declarant_present' },
  { value: 'urgent_cargo', label: 'open.reason.urgent_cargo', help: 'open.reason.urgent_cargo.help' },
  { value: 'supervisor_instruction', label: 'open.reason.supervisor_instruction' },
  { value: 'other', label: 'open.reason.other' },
];

/** What the API's refusals mean here, in plain words. */
const REFUSALS: Readonly<Record<string, MessageKey>> = {
  inspection_exists: 'open.refused.exists',
  report_exists: 'open.refused.reported',
  outside_office: 'open.refused.office',
  no_active_taxonomy: 'open.refused.setup',
  no_active_settings: 'open.refused.setup',
  no_active_policy: 'open.refused.setup',
};

function refusal(error: unknown): MessageKey | undefined {
  return error instanceof ApiProblem ? REFUSALS[error.code] : undefined;
}

interface OpenDialogProps {
  readonly open: boolean;
  readonly onClose: () => void;
  readonly decisionId: string;
  readonly declarationId: string;
}

/**
 * Opening a declaration directly, rather than with "start next", needs a reason, which the audit
 * log records (ADR 0013): the declarant is there, the goods are urgent, a supervisor asked, or
 * another reason written down.
 */
export function OpenDialog({ open, onClose, decisionId, declarationId }: OpenDialogProps) {
  const navigate = useNavigate();
  // Once opened, the inspection's page takes the focus, not the button that opened the dialog.
  const leaving = useRef(false);
  const opened = (inspectionId: string) => {
    leaving.current = true;
    onClose();
    void navigate(`/inspections/${inspectionId}`);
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
      labelledBy="open-title"
      describedBy="open-lede"
      className="open-dialog"
    >
      <OpenForm decisionId={decisionId} declarationId={declarationId} close={onClose} opened={opened} />
    </Dialog>
  );
}

interface OpenFormProps {
  readonly decisionId: string;
  readonly declarationId: string;
  readonly close: () => void;
  readonly opened: (inspectionId: string) => void;
}

function OpenForm({ decisionId, declarationId, close, opened }: OpenFormProps) {
  const t = useT();
  const opening = useOpenInspection();
  const [reason, setReason] = useState<OpeningReason | null>(null);
  const [note, setNote] = useState('');
  const [tried, setTried] = useState(false);
  const firstChoice = useRef<HTMLInputElement>(null);
  const noteField = useRef<HTMLTextAreaElement>(null);
  const missingReason = reason === null;
  const missingNote = reason === 'other' && note.trim() === '';

  const choose = (chosen: OpeningReason) => {
    setReason(chosen);
    // A note is only asked for another reason: one written for it does not go with a listed one.
    if (chosen !== 'other') {
      setNote('');
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setTried(true);
    // The focus goes to what is missing; the message is announced (role="alert").
    if (missingReason) {
      firstChoice.current?.focus();
      return;
    }
    if (missingNote) {
      noteField.current?.focus();
      return;
    }
    opening.mutate(
      { decisionId, reason, note: note.trim() === '' ? null : note.trim() },
      { onSuccess: (inspection) => opened(inspection.id) },
    );
  };

  const message = refusal(opening.error);
  return (
    <form className="open-form" onSubmit={submit} noValidate>
      <h2 className="dialog__title" id="open-title">
        {t('open.title', { id: declarationId })}
      </h2>
      <p className="open-form__lede" id="open-lede">
        {t('open.lede')}
      </p>
      <fieldset
        className="open-form__reasons"
        aria-describedby={tried && missingReason ? 'open-reason-error' : undefined}
      >
        <legend className="field__label">{t('open.why')}</legend>
        {REASONS.map((item, index) => (
          <label key={item.value} className="choice">
            <input
              type="radio"
              name="opening-reason"
              value={item.value}
              checked={reason === item.value}
              onChange={() => choose(item.value)}
              {...(index === 0 ? { 'data-autofocus': '', ref: firstChoice } : {})}
            />
            <span className="choice__text">
              <span className="choice__label">{t(item.label)}</span>
              {item.help ? <span className="choice__help">{t(item.help)}</span> : null}
            </span>
          </label>
        ))}
        {tried && missingReason ? (
          <p className="field__error" id="open-reason-error" role="alert">
            <Icon name="alert" /> {t('open.reason.missing')}
          </p>
        ) : null}
      </fieldset>
      {reason === 'other' ? (
        <div className="field">
          <label className="field__label" htmlFor="open-note">
            {t('open.note')}
          </label>
          <textarea
            ref={noteField}
            id="open-note"
            className="textarea"
            value={note}
            maxLength={2000}
            required
            aria-invalid={tried && missingNote}
            aria-describedby={tried && missingNote ? 'open-note-error' : undefined}
            onChange={(event) => setNote(event.target.value)}
          />
          {tried && missingNote ? (
            <p className="field__error" id="open-note-error" role="alert">
              <Icon name="alert" /> {t('open.note.missing')}
            </p>
          ) : null}
        </div>
      ) : null}
      {opening.isError ? <ProblemView error={opening.error} {...(message ? { message: t(message) } : {})} /> : null}
      <div className="actions">
        <button type="submit" className="button button--primary" disabled={opening.isPending}>
          {opening.isPending ? t('open.submitting') : t('open.submit')}
          <Icon name="arrowRight" />
        </button>
        <button type="button" className="button button--secondary" onClick={close}>
          {t('action.cancel')}
        </button>
      </div>
    </form>
  );
}
