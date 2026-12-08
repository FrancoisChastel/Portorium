import { useEffect, useRef, type ReactNode } from 'react';
import { useLocation } from 'react-router';
import { Icon } from '../../components/ui/Icon';
import { useT } from '../../i18n/I18nProvider';
import { fieldsOf, isLineLevel, textIn, type FindingType, type TaxonomyDocument } from '../../lib/taxonomy';
import { InfractionBadge, LineMarker } from './badges';
import { Conflicts, Corrections, FieldTable, Keywords, ReferenceView, SummarySentence } from './DetailSections';
import { shouldFocusDetail } from './params';
import './type-detail.css';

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

  const backToList = () => {
    document.getElementById(`row-${type.code}`)?.focus();
  };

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
