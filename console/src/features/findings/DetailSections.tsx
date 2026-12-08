import { Link, useSearchParams } from 'react-router';
import { Icon, type IconName } from '../../components/ui/Icon';
import { useT } from '../../i18n/I18nProvider';
import {
  fieldsOf,
  isLineLevel,
  summaryParts,
  textIn,
  type FindingField,
  type FindingType,
  type TaxonomyDocument,
} from '../../lib/taxonomy';
import { correctionPhrase, prefillSource } from './corrections';
import { PARAM, withParams } from './params';
import { fieldKindText } from './words';

/** The sections of a type's detail panel. */

export function FieldTable({ fields, language }: { fields: readonly FindingField[]; language: string }) {
  const t = useT();
  if (fields.length === 0) {
    return <p className="muted">{t('type.fields.none')}</p>;
  }
  return (
    <table className="fields">
      <thead>
        <tr>
          <th scope="col">{t('type.fields.field')}</th>
          <th scope="col">{t('type.fields.kind')}</th>
          <th scope="col">{t('type.fields.entry')}</th>
        </tr>
      </thead>
      <tbody>
        {fields.map((field) => (
          <tr key={field.name}>
            <td>
              <span className="fields__label">{textIn(field.label, language)}</span>
              <code className="fields__name">{field.name}</code>
              {field.hint ? <span className="fields__hint">{textIn(field.hint, language)}</span> : null}
              {(field.options ?? []).length > 0 ? (
                <ul role="list" className="fields__options" aria-label={t('type.fields.options')}>
                  {(field.options ?? []).map((option) => (
                    <li key={option.value}>
                      {textIn(option.label, language)} <code>{option.value}</code>
                    </li>
                  ))}
                </ul>
              ) : null}
            </td>
            <td>{fieldKindText(t, field.type)}</td>
            <td>
              {field.required ? (
                <span className="fields__required">{t('type.fields.required')}</span>
              ) : (
                <span className="muted">{t('type.fields.optional')}</span>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function SummarySentence({ type, language }: { type: FindingType; language: string }) {
  const labels = new Map(fieldsOf(type).map((field) => [field.name, textIn(field.label, language)]));
  return (
    <p className="summary-sentence">
      {summaryParts(textIn(type.summary, language)).map((part, index) =>
        part.kind === 'text' ? (
          <span key={index}>{part.text}</span>
        ) : (
          <span key={index} className="placeholder-chip" title={`{${part.name}}`}>
            {labels.get(part.name) ?? `{${part.name}}`}
          </span>
        ),
      )}
    </p>
  );
}

const DIRECTION_ICON: Readonly<Record<string, IconName | undefined>> = {
  increase: 'arrowUp',
  decrease: 'arrowDown',
};

export function Corrections({ type, language }: { type: FindingType; language: string }) {
  const t = useT();
  const mappings = type.correctable_from ?? [];
  if (mappings.length === 0) {
    return <p className="muted">{t('type.corrections.none')}</p>;
  }
  const labels = new Map(fieldsOf(type).map((field) => [field.name, textIn(field.label, language)]));
  return (
    <ul role="list" className="mappings">
      {mappings.map((mapping, index) => {
        const prefill = Object.entries(mapping.prefill ?? {});
        return (
          <li key={index} className="mapping">
            <span className="mapping__icon">
              <Icon name={DIRECTION_ICON[mapping.direction] ?? 'arrowBoth'} />
            </span>
            <div>
              <p className="mapping__what">
                <span className="mapping__lead">{t('type.corrections.lead')}</span> {correctionPhrase(t, mapping)}
              </p>
              {prefill.length > 0 ? (
                <ul role="list" className="mapping__prefill" aria-label={t('type.corrections.prefills')}>
                  {prefill.map(([name, source]) => (
                    <li key={name}>
                      <span className="mapping__field">{labels.get(name) ?? name}</span>
                      <span aria-hidden="true"> ← </span>
                      <span className="visually-hidden"> {t('type.corrections.takes')} </span>
                      {prefillSource(t, source)}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="mapping__prefill muted">{t('type.corrections.noPrefill')}</p>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}

interface ConflictsProps {
  readonly type: FindingType;
  readonly taxonomy: TaxonomyDocument;
  readonly language: string;
}

export function Conflicts({ type, taxonomy, language }: ConflictsProps) {
  const t = useT();
  const [params] = useSearchParams();
  const conflicts = type.conflicts ?? [];
  if (conflicts.length === 0) {
    return <p className="muted">{t('type.conflicts.none')}</p>;
  }
  return (
    <ul role="list" className="conflicts">
      {conflicts.map((code) => {
        const other = taxonomy.types.find((item) => item.code === code);
        const sameLine = other !== undefined && isLineLevel(type) && isLineLevel(other);
        return (
          <li key={code}>
            <Link to={{ search: withParams(params, { [PARAM.type]: code }) }}>
              <span className="mono">{code}</span> {other ? textIn(other.label, language) : ''}
            </Link>
            <span className="muted"> · {t(sameLine ? 'type.conflicts.sameLine' : 'type.conflicts.sameInspection')}</span>
          </li>
        );
      })}
    </ul>
  );
}

export function Keywords({ words }: { words: readonly string[] }) {
  const t = useT();
  if (words.length === 0) {
    return <p className="muted">{t('type.keywords.none')}</p>;
  }
  return (
    <ul role="list" className="keywords">
      {words.map((word) => (
        <li key={word}>{word}</li>
      ))}
    </ul>
  );
}

export function ReferenceView({ type }: { type: FindingType }) {
  const t = useT();
  const reference = type.wco_ref;
  if (!reference) {
    return <p className="muted">{t('type.reference.none')}</p>;
  }
  return (
    <p className="reference">
      <span>{reference.text}</span>
      {reference.verified ? (
        <span className="pill pill--ok">
          <Icon name="check" />
          {t('type.reference.verified')}
        </span>
      ) : (
        <span className="pill pill--todo" title={t('type.reference.toVerify.help')}>
          {t('type.reference.toVerify')}
        </span>
      )}
    </p>
  );
}
