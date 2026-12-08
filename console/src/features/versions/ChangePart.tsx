import { useCallback } from 'react';
import { localeOf, type MessageKey } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import type { FieldOption, TextChange, TypePart } from '../../lib/diff';
import { textIn, type FindingField, type FindingType, type Reference } from '../../lib/taxonomy';
import { correctionPhrase } from '../findings/corrections';
import { fieldKindText, severityText, type Translate } from '../findings/words';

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
  return <BeforeAfter what={prefix ? `${prefix} · ${what}` : what} before={part.before} after={part.after} />;
}

function BeforeAfter({ what, before, after }: { what: string; before: string | null; after: string | null }) {
  const { t } = useI18n();
  return (
    <li className="part part--pair">
      <span className="part__what">{what}</span>
      <span className="part__pair">
        <span className="part__side">
          <span className="label">{t('changes.before')}</span>
          {before === null ? <span className="muted">{t('changes.nothing')}</span> : <del>{before}</del>}
        </span>
        <span className="part__side">
          <span className="label">{t('changes.after')}</span>
          {after === null ? <span className="muted">{t('changes.nothing')}</span> : <ins>{after}</ins>}
        </span>
      </span>
    </li>
  );
}

function Single({ what, added, removed }: { what: string; added?: string; removed?: string }) {
  return (
    <li className="part">
      <span className="part__what">{what}</span>
      {added !== undefined ? <ins>{added}</ins> : <del>{removed}</del>}
    </li>
  );
}

function Words({ what, added, removed }: { what: string; added: readonly string[]; removed: readonly string[] }) {
  return (
    <li className="part">
      <span className="part__what">{what}</span>
      <span className="part__words">
        {added.map((word) => (
          <ins key={`+${word}`}>+ {word}</ins>
        ))}
        {removed.map((word) => (
          <del key={`-${word}`}>− {word}</del>
        ))}
      </span>
    </li>
  );
}

interface ChangePartProps {
  readonly part: TypePart;
  readonly before: FindingType;
  readonly after: FindingType;
  readonly language: string;
}

/** One part of a changed type, in words, with what it was and what it becomes. */
export function ChangePart({ part, before, after, language }: ChangePartProps) {
  const { t } = useI18n();
  const languageName = useLanguageName();
  const field = (name: string) => fieldNamed(before, after, name);
  const fieldLabel = (name: string) => {
    const found = field(name);
    return found ? textIn(found.label, language) : name;
  };
  const optionLabel = (name: string, value: string) => {
    const option = optionOf(before, after, name, value);
    return option ? `${textIn(option.label, language)} (${value})` : value;
  };
  const yesNo = (value: boolean) => t(value ? 'changes.yes' : 'changes.no');
  const entry = (required: boolean) => t(required ? 'type.fields.required' : 'type.fields.optional');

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
        <BeforeAfter what={t('changes.part.severity')} before={severityText(t, part.before)} after={severityText(t, part.after)} />
      );
    case 'field-added':
      return <Single what={t('changes.part.fieldAdded')} added={describeField(t, part.field, language)} />;
    case 'field-removed':
      return <Single what={t('changes.part.fieldRemoved')} removed={describeField(t, part.field, language)} />;
    case 'field-text':
      return (
        <BeforeAfter
          what={t(part.part === 'label' ? 'changes.part.fieldLabel' : 'changes.part.fieldHint', {
            field: fieldLabel(part.name),
            language: languageName(part.language),
          })}
          before={part.before}
          after={part.after}
        />
      );
    case 'field-kind':
      return (
        <BeforeAfter
          what={t('changes.part.fieldKind', { field: fieldLabel(part.name) })}
          before={fieldKindText(t, part.before)}
          after={fieldKindText(t, part.after)}
        />
      );
    case 'field-required':
      return (
        <BeforeAfter
          what={t('changes.part.fieldEntry', { field: fieldLabel(part.name) })}
          before={entry(part.before)}
          after={entry(part.after)}
        />
      );
    case 'option-added':
    case 'option-removed':
      return (
        <Single
          what={t(part.kind === 'option-added' ? 'changes.part.optionAdded' : 'changes.part.optionRemoved', {
            field: fieldLabel(part.name),
          })}
          {...(part.kind === 'option-added'
            ? { added: optionText(part.option, language) }
            : { removed: optionText(part.option, language) })}
        />
      );
    case 'option-label':
      return (
        <BeforeAfter
          what={t('changes.part.optionLabel', {
            field: fieldLabel(part.name),
            option: part.value,
            language: languageName(part.language),
          })}
          before={part.before}
          after={part.after}
        />
      );
    case 'options-order':
      return (
        <BeforeAfter
          what={t('changes.part.optionsOrder', { field: fieldLabel(part.name) })}
          before={part.before.map((value) => optionLabel(part.name, value)).join(' · ')}
          after={part.after.map((value) => optionLabel(part.name, value)).join(' · ')}
        />
      );
    case 'fields-order':
      return (
        <BeforeAfter
          what={t('changes.part.fieldsOrder')}
          before={part.before.map(fieldLabel).join(' · ')}
          after={part.after.map(fieldLabel).join(' · ')}
        />
      );
    case 'keywords':
      return (
        <Words
          what={t('changes.part.keywords', { language: languageName(part.language) })}
          added={part.added}
          removed={part.removed}
        />
      );
    case 'mapping-added':
      return <Single what={t('changes.part.mappingAdded')} added={correctionPhrase(t, part.mapping)} />;
    case 'mapping-removed':
      return <Single what={t('changes.part.mappingRemoved')} removed={correctionPhrase(t, part.mapping)} />;
    case 'conflicts':
      return <Words what={t('changes.part.conflicts')} added={part.added} removed={part.removed} />;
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

function fieldNamed(before: FindingType, after: FindingType, name: string): FindingField | undefined {
  return (after.fields ?? []).find((item) => item.name === name) ?? (before.fields ?? []).find((item) => item.name === name);
}

function optionOf(before: FindingType, after: FindingType, name: string, value: string): FieldOption | undefined {
  const inType = (type: FindingType) =>
    (type.fields ?? []).find((item) => item.name === name)?.options?.find((option) => option.value === value);
  return inType(after) ?? inType(before);
}

function optionText(option: FieldOption, language: string): string {
  return `${textIn(option.label, language)} (${option.value})`;
}

function describeField(t: Translate, field: FindingField, language: string): string {
  const parts = [
    textIn(field.label, language),
    fieldKindText(t, field.type),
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
