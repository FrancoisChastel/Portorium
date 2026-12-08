import { Link, useSearchParams } from 'react-router';
import { useI18n } from '../../i18n/I18nProvider';
import { isUnchanged, type Move, type TaxonomyDiff } from '../../lib/diff';
import { contentLanguage, textIn, type FindingType, type TaxonomyDocument } from '../../lib/taxonomy';
import { FOCUS_ALWAYS, PARAM, withParams } from '../findings/params';
import { ChangePart, TextChangeRow } from './ChangePart';
import { LanguageChanges } from './LanguageChanges';
import './changes.css';

interface ChangesPanelProps {
  readonly diff: TaxonomyDiff;
  readonly before: TaxonomyDocument;
  readonly after: TaxonomyDocument;
  readonly comparedWith: number;
}

/** What a draft changes compared with the version in force, computed in the console. */
export function ChangesPanel({ diff, before, after, comparedWith }: ChangesPanelProps) {
  const { t, tp, lang } = useI18n();
  const language = contentLanguage(after, lang);
  const oldLanguage = contentLanguage(before, lang);
  const counts = [
    tp('changes.changed', diff.typesChanged.length),
    tp('changes.added', diff.typesAdded.length),
    tp('changes.removed', diff.typesRemoved.length),
    ...(diff.typesMoved.length ? [tp('changes.moved', diff.typesMoved.length)] : []),
  ];

  return (
    <section className="card changes" aria-labelledby="changes-heading">
      <header className="changes__head">
        <h2 className="section-title" id="changes-heading">
          {t('changes.title', { version: comparedWith })}
        </h2>
        <p className="changes__summary">{counts.join(' · ')}</p>
      </header>

      {isUnchanged(diff) ? <p className="changes__none">{t('changes.none', { version: comparedWith })}</p> : null}

      <LanguageChanges diff={diff} />
      <CategoryChanges diff={diff} language={language} oldLanguage={oldLanguage} after={after} />
      <TypeGroup title={t('changes.typesAdded')} types={diff.typesAdded} language={language} mark="added" />
      <TypeGroup title={t('changes.typesRemoved')} types={diff.typesRemoved} language={oldLanguage} />
      <Moves title={t('changes.typesMoved')} moves={diff.typesMoved} label={(code) => typeLabel(after, code, language)} />

      {diff.typesChanged.length > 0 ? (
        <div className="changes__group">
          <h3 className="changes__group-title">{t('changes.typesChanged')}</h3>
          <ol role="list" className="changes__types">
            {diff.typesChanged.map((change) => (
              <li key={change.code} className="change">
                <h4 className="change__title">
                  <TypeLink code={change.code} />
                  <span>{textIn(change.after.label, language)}</span>
                </h4>
                <ul role="list" className="change__parts">
                  {change.parts.map((part, index) => (
                    <ChangePart key={index} part={part} before={change.before} after={change.after} language={language} />
                  ))}
                </ul>
              </li>
            ))}
          </ol>
        </div>
      ) : null}
    </section>
  );
}

function typeLabel(document: TaxonomyDocument, code: string, language: string): string {
  return textIn(document.types.find((type) => type.code === code)?.label, language);
}

interface CategoryChangesProps {
  readonly diff: TaxonomyDiff;
  readonly language: string;
  readonly oldLanguage: string;
  readonly after: TaxonomyDocument;
}

function CategoryChanges({ diff, language, oldLanguage, after }: CategoryChangesProps) {
  const { t } = useI18n();
  const count =
    diff.categoriesAdded.length + diff.categoriesRemoved.length + diff.categoriesChanged.length + diff.categoriesMoved.length;
  if (count === 0) {
    return null;
  }
  const label = (code: string) => textIn(after.categories.find((item) => item.code === code)?.label, language);
  return (
    <div className="changes__group">
      <h3 className="changes__group-title">{t('changes.categories')}</h3>
      <ul role="list" className="change__parts">
        {diff.categoriesAdded.map((category) => (
          <li key={`+${category.code}`} className="part">
            <span className="part__what">{t('changes.categoryAdded')}</span>
            <ins>
              {textIn(category.label, language)} <code>{category.code}</code>
            </ins>
          </li>
        ))}
        {diff.categoriesRemoved.map((category) => (
          <li key={`-${category.code}`} className="part">
            <span className="part__what">{t('changes.categoryRemoved')}</span>
            <del>
              {textIn(category.label, oldLanguage)} <code>{category.code}</code>
            </del>
          </li>
        ))}
        {diff.categoriesChanged.flatMap((change) =>
          change.parts.map((part) => (
            <TextChangeRow key={`${change.code}-${part.kind}-${part.language}`} part={part} prefix={change.code} />
          )),
        )}
        {diff.categoriesMoved.map((move) => (
          <MoveRow key={move.code} move={move} label={label(move.code)} />
        ))}
      </ul>
    </div>
  );
}

function TypeGroup({
  title,
  types,
  language,
  mark,
}: {
  title: string;
  types: readonly FindingType[];
  language: string;
  mark?: 'added';
}) {
  if (types.length === 0) {
    return null;
  }
  return (
    <div className="changes__group">
      <h3 className="changes__group-title">{title}</h3>
      <ul role="list" className="change__parts">
        {types.map((type) => (
          <li key={type.code} className="part part--type">
            {mark ? <TypeLink code={type.code} /> : <code className="change__code">{type.code}</code>}
            {mark ? <ins>{textIn(type.label, language)}</ins> : <del>{textIn(type.label, language)}</del>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Moves({ title, moves, label }: { title: string; moves: readonly Move[]; label: (code: string) => string }) {
  if (moves.length === 0) {
    return null;
  }
  return (
    <div className="changes__group">
      <h3 className="changes__group-title">{title}</h3>
      <ul role="list" className="change__parts">
        {moves.map((move) => (
          <MoveRow key={move.code} move={move} label={label(move.code)} link />
        ))}
      </ul>
    </div>
  );
}

function MoveRow({ move, label, link = false }: { move: Move; label: string; link?: boolean }) {
  const { t } = useI18n();
  return (
    <li className="part part--type">
      {link ? <TypeLink code={move.code} /> : <code className="change__code">{move.code}</code>}
      <span>
        {label} <span className="muted">· {t('changes.position', { from: move.from, to: move.to })}</span>
      </span>
    </li>
  );
}

/** Opens the type in the content below, in the browser's history, and moves the focus to it. */
function TypeLink({ code }: { code: string }) {
  const { t } = useI18n();
  const [params] = useSearchParams();
  return (
    <Link
      className="change__code"
      to={{ search: withParams(params, { [PARAM.type]: code, [PARAM.category]: null, [PARAM.query]: null }) }}
      state={FOCUS_ALWAYS}
      preventScrollReset
      title={t('changes.show')}
    >
      {code}
    </Link>
  );
}

