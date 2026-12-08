import { Link, useSearchParams } from 'react-router';
import { formatNumber } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { textIn, type Category } from '../../lib/taxonomy';
import { PARAM, withParams } from './params';

interface CategoryRailProps {
  readonly categories: readonly Category[];
  readonly counts: ReadonlyMap<string, number>;
  readonly total: number;
  readonly current: string | null;
  readonly language: string;
}

/** The categories, each with how many types it holds (or match the search). */
export function CategoryRail({ categories, counts, total, current, language }: CategoryRailProps) {
  const { t, lang } = useI18n();
  const [params] = useSearchParams();
  const entries = [
    { code: null, label: t('findings.allCategories'), count: total },
    ...categories.map((category) => ({
      code: category.code,
      label: textIn(category.label, language),
      count: counts.get(category.code) ?? 0,
    })),
  ];
  return (
    <nav className="rail" aria-label={t('findings.categories')}>
      <ul role="list">
        {entries.map((entry) => (
          <li key={entry.code ?? 'all'}>
            <Link
              to={{ search: withParams(params, { [PARAM.category]: entry.code }) }}
              aria-current={entry.code === current ? 'true' : undefined}
              className={entry.count === 0 ? 'rail__item rail__item--empty' : 'rail__item'}
              replace
            >
              <span className="rail__label">
                {entry.label}
                {entry.code ? <span className="rail__code">{entry.code}</span> : null}
              </span>
              <span className="rail__count">{formatNumber(lang, entry.count)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
