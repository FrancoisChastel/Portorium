import { useI18n } from '../../i18n/I18nProvider';
import type { TaxonomyDiff } from '../../lib/diff';
import { useLanguageName } from './ChangePart';

/** Languages added or removed, summarised once, and their order, whose first is the default. */
export function LanguageChanges({ diff }: { diff: TaxonomyDiff }) {
  const { t, tp } = useI18n();
  const languageName = useLanguageName();
  const { languagesAdded, languagesRemoved, languageOrder } = diff;
  if (languagesAdded.length + languagesRemoved.length === 0 && languageOrder === null) {
    return null;
  }
  const coverage = (types: number, categories: number) =>
    t('changes.coverage', { types: tp('versions.types', types), categories: tp('versions.categories', categories) });
  const names = (codes: readonly string[]) => codes.map(languageName).join(', ');
  return (
    <div className="changes__group">
      <h3 className="changes__group-title">{t('changes.languages')}</h3>
      <ul role="list" className="change__parts">
        {languagesAdded.map((added) => (
          <li key={`+${added.language}`} className="part">
            <span className="part__what">{t('changes.languageAdded', { language: languageName(added.language) })}</span>
            <ins>{coverage(added.types, added.categories)}</ins>
          </li>
        ))}
        {languagesRemoved.map((removed) => (
          <li key={`-${removed.language}`} className="part">
            <span className="part__what">{t('changes.languageRemoved', { language: languageName(removed.language) })}</span>
            <del>{coverage(removed.types, removed.categories)}</del>
          </li>
        ))}
        {languageOrder ? (
          <li className="part part--pair">
            <span className="part__what">{t('changes.languageOrder')}</span>
            <span className="part__pair">
              <span className="part__side">
                <span className="label">{t('changes.before')}</span>
                <del>{names(languageOrder.before)}</del>
              </span>
              <span className="part__side">
                <span className="label">{t('changes.after')}</span>
                <ins>{names(languageOrder.after)}</ins>
              </span>
            </span>
          </li>
        ) : null}
      </ul>
    </div>
  );
}
