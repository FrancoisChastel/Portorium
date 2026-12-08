import { useCallback } from 'react';
import { localeOf, type MessageKey } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import type { TextChange, TypePart } from '../../lib/diff';
import { textIn, type FindingField, type Reference } from '../../lib/taxonomy';
import { severityLabel } from '../findings/badges';
import { correctionPhrase } from '../findings/corrections';
import { fieldTypeKey } from '../findings/TypeDetail';

/** A language code named in the console's language: "fr" is "French", or "français". */
export function useLanguageName(): (code: string) => string {
  const { lang } = useI18n();
  return useCallback(
    (code: string) => {
      try {
        return new Intl.DisplayNames([localeOf(lang)], { type: 'language' }).of(code) ?? code;
      } catch {
        return code;
      }
    },
    [lang],
  );
}

const TEXT_KIND: Readonly<Record<TextChange['kind'], MessageKey>> = {
  label: 'changes.part.label',
  description: 'changes.part.description',
  summary: 'changes.part.summary',
};

/** A reworded text, with its language, before and after. */
export function TextChangeRow({ part, prefix }: { part: TextChange; prefix?: string }) {
  const { t } = useI18n();
  const languageName = useLanguageName();
  const what = t(TEXT_KIND[part.kind], { language: languageName(part.language) });
  return (
    <BeforeAfter
      what={prefix ? `${prefix} · ${what}` : what}
      before={part.before ?? t('changes.nothing')}
      after={part.after ?? t('changes.nothing')}
    />
  );
}

function BeforeAfter({ what, before, after }: { what: string; before: string; after: string }) {
  const { t } = useI18n();
  return (
    <li className="part part--pair">
      <span className="part__what">{what}</span>
      <span className="part__pair">
        <span className="part__side">
          <span className="label">{t('changes.before')}</span>
          <del>{before}</del>
        </span>
        <span className="part__side">
          <span className="label">{t('changes.after')}</span>
          <ins>{after}</ins>
        </span>
      </span>
    </li>
  );
}

interface ChangePartProps {
  readonly part: TypePart;
  readonly language: string;
}

/** One part of a changed type, in words, with what it was and what it becomes. */
export function ChangePart({ part, language }: ChangePartProps) {
  const { t } = useI18n();
  const languageName = useLanguageName();
  const describe = (field: FindingField) => describeField(t, field, language);
  const yesNo = (value: boolean) => t(value ? 'changes.yes' : 'changes.no');

  switch (part.kind) {
    case 'label':
    case 'description':
    case 'summary':
      return <TextChangeRow part={part} />;
    case 'category':
      return <BeforeAfter what={t('changes.part.category')} before={part.before} after={part.after} />;
    case 'infraction':
      return <BeforeAfter what={t('changes.part.infraction')} before={yesNo(part.before)} after={yesNo(part.after)} />;
    case 'severity':
      return (
        <BeforeAfter
          what={t('changes.part.severity')}
          before={t(severityLabel(part.before))}
          after={t(severityLabel(part.after))}
        />
      );
    case 'field-added':
      return <Single what={t('changes.part.fieldAdded')} added={describe(part.field)} />;
    case 'field-removed':
      return <Single what={t('changes.part.fieldRemoved')} removed={describe(part.field)} />;
    case 'field-changed':
      return (
        <BeforeAfter
          what={t('changes.part.fieldChanged', { field: textIn(part.after.label, language) })}
          before={describe(part.before)}
          after={describe(part.after)}
        />
      );
    case 'keywords':
      return (
        <li className="part">
          <span className="part__what">{t('changes.part.keywords', { language: languageName(part.language) })}</span>
          <span className="part__words">
            {part.added.map((word) => (
              <ins key={`+${word}`}>+ {word}</ins>
            ))}
            {part.removed.map((word) => (
              <del key={`-${word}`}>− {word}</del>
            ))}
          </span>
        </li>
      );
    case 'mapping-added':
      return <Single what={t('changes.part.mappingAdded')} added={correctionPhrase(t, part.mapping)} />;
    case 'mapping-removed':
      return <Single what={t('changes.part.mappingRemoved')} removed={correctionPhrase(t, part.mapping)} />;
    case 'conflicts':
      return (
        <li className="part">
          <span className="part__what">{t('changes.part.conflicts')}</span>
          <span className="part__words">
            {part.added.map((code) => (
              <ins key={`+${code}`}>+ {code}</ins>
            ))}
            {part.removed.map((code) => (
              <del key={`-${code}`}>− {code}</del>
            ))}
          </span>
        </li>
      );
    case 'reference':
      return (
        <BeforeAfter
          what={t('changes.part.reference')}
          before={describeReference(t, part.before)}
          after={describeReference(t, part.after)}
        />
      );
  }
}

function Single({ what, added, removed }: { what: string; added?: string; removed?: string }) {
  return (
    <li className="part">
      <span className="part__what">{what}</span>
      {added !== undefined ? <ins>{added}</ins> : <del>{removed}</del>}
    </li>
  );
}

type Translate = ReturnType<typeof useI18n>['t'];

function describeField(t: Translate, field: FindingField, language: string): string {
  const parts = [
    textIn(field.label, language),
    t(fieldTypeKey(field)),
    t(field.required ? 'type.fields.required' : 'type.fields.optional'),
  ];
  const options = (field.options ?? []).map((option) => textIn(option.label, language));
  if (options.length > 0) {
    parts.push(options.join(', '));
  }
  if (field.hint) {
    parts.push(textIn(field.hint, language));
  }
  return parts.join(' · ');
}

function describeReference(t: Translate, reference: Reference | null): string {
  if (!reference) {
    return t('type.reference.none');
  }
  const state = t(reference.verified ? 'type.reference.verified' : 'type.reference.toVerify');
  return `${reference.text} (${state})`;
}
