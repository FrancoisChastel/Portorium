import { useEffect, useRef, type ReactNode } from 'react';
import { Link, useLocation, useSearchParams } from 'react-router';
import { Icon } from '../../components/ui/Icon';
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
import { InfractionBadge, LineMarker } from './badges';
import { correctionPhrase, prefillSource } from './corrections';
import { PARAM, shouldFocusDetail, withParams } from './params';

interface TypeDetailProps {
  readonly type: FindingType;
  readonly taxonomy: TaxonomyDocument;
  readonly language: string;
}

/** Everything about one finding type, in plain words first and codes second. */
export function TypeDetail({ type, taxonomy, language }: TypeDetailProps) {
  const t = useT();
  const heading = useRef<HTMLHeadingElement>(null);
  const location = useLocation();
  const category = taxonomy.categories.find((item) => item.code === type.category);

  useEffect(() => {
    if (shouldFocusDetail(location.state)) {
      heading.current?.focus();
    }
  }, [type.code, location.key, location.state]);

  const backToList = () => document.getElementById(`row-${type.code}`)?.focus();

  return (
    <article className="detail card" aria-labelledby="type-detail-heading">
      <button type="button" className="button button--ghost button--small detail__back" onClick={backToList}>
        <Icon name="back" />
        {t('type.backToList')}
      </button>
      <header className="detail__head">
        <p className="detail__eyebrow">
          <span className="mono">{type.code}</span>
          {category ? <span> · {textIn(category.label, language)}</span> : null}
        </p>
        <h2 className="detail__title" id="type-detail-heading" tabIndex={-1} ref={heading}>
          {textIn(type.label, language)}
        </h2>
        <div className="detail__badges">
          <InfractionBadge type={type} />
          {isLineLevel(type) ? <LineMarker /> : null}
        </div>
        <p className="detail__description">{textIn(type.description, language)}</p>
      </header>

      <Section title={t('type.fields')}>
        <FieldTable fields={fieldsOf(type)} language={language} />
      </Section>

      <Section title={t('type.summary')} help={t('type.summary.help')}>
        <SummarySentence type={type} language={language} />
      </Section>

      <Section title={t('type.corrections')}>
        <Corrections type={type} language={language} />
      </Section>

      <Section title={t('type.conflicts')}>
        <Conflicts type={type} taxonomy={taxonomy} language={language} />
      </Section>

      <Section title={t('type.keywords')}>
        <Keywords words={type.keywords?.[language] ?? []} />
      </Section>

      <Section title={t('type.reference')}>
        <ReferenceView type={type} />
      </Section>
    </article>
  );
}

function Section({ title, help, children }: { title: string; help?: string; children: ReactNode }) {
  return (
    <section className="detail__section">
      <h3 className="detail__section-title">{title}</h3>
      {help ? <p className="detail__help">{help}</p> : null}
      {children}
    </section>
  );
}

const FIELD_TYPE = {
  string: 'fieldType.string',
  text: 'fieldType.text',
  number: 'fieldType.number',
  amount: 'fieldType.amount',
  enum: 'fieldType.enum',
  date: 'fieldType.date',
  line: 'fieldType.line',
} as const;

export function fieldTypeKey(field: FindingField) {
  return FIELD_TYPE[field.type];
}

function FieldTable({ fields, language }: { fields: readonly FindingField[]; language: string }) {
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
            <td>{t(fieldTypeKey(field))}</td>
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

function SummarySentence({ type, language }: { type: FindingType; language: string }) {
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

const DIRECTION_ICON = { increase: 'arrowUp', decrease: 'arrowDown', any: 'arrowBoth' } as const;

function Corrections({ type, language }: { type: FindingType; language: string }) {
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
              <Icon name={DIRECTION_ICON[mapping.direction]} />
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
                      {t(prefillSource(source))}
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

function Conflicts({ type, taxonomy, language }: { type: FindingType; taxonomy: TaxonomyDocument; language: string }) {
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
            <Link to={{ search: withParams(params, { [PARAM.type]: code }) }} replace>
              <span className="mono">{code}</span> {other ? textIn(other.label, language) : ''}
            </Link>
            <span className="muted"> · {t(sameLine ? 'type.conflicts.sameLine' : 'type.conflicts.sameInspection')}</span>
          </li>
        );
      })}
    </ul>
  );
}

function Keywords({ words }: { words: readonly string[] }) {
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

function ReferenceView({ type }: { type: FindingType }) {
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
