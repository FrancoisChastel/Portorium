import { useMemo } from 'react';
import { useSearchParams } from 'react-router';
import { Icon } from '../../components/ui/Icon';
import { useI18n } from '../../i18n/I18nProvider';
import { searchTypes } from '../../lib/search';
import { contentLanguage, countByCategory, type TaxonomyDocument } from '../../lib/taxonomy';
import { CategoryRail } from './CategoryRail';
import { PARAM } from './params';
import { TypeDetail } from './TypeDetail';
import { TypeList } from './TypeList';
import './browser.css';

interface TaxonomyBrowserProps {
  readonly taxonomy: TaxonomyDocument;
  /** Types to point out to a reviewer: added or changed since the version in force. */
  readonly marks?: ReadonlyMap<string, 'added' | 'changed'>;
}

/**
 * Categories, a search, the finding types and the detail of the one chosen. What is shown
 * is kept in the URL: `category`, `q` and `type`.
 */
export function TaxonomyBrowser({ taxonomy, marks }: TaxonomyBrowserProps) {
  const { lang, t, tp } = useI18n();
  const [params, setParams] = useSearchParams();
  const language = contentLanguage(taxonomy, lang);
  const query = params.get(PARAM.query) ?? '';
  const requested = params.get(PARAM.category);
  const category = taxonomy.categories.some((item) => item.code === requested) ? requested : null;
  const selected = taxonomy.types.find((type) => type.code === params.get(PARAM.type)) ?? null;

  const matching = useMemo(() => searchTypes(taxonomy.types, query, language), [taxonomy, query, language]);
  const counts = useMemo(() => countByCategory(matching), [matching]);
  const visible = category === null ? matching : matching.filter((type) => type.category === category);

  const setQuery = (value: string) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (value) {
          next.set(PARAM.query, value);
        } else {
          next.delete(PARAM.query);
        }
        return next;
      },
      { replace: true, preventScrollReset: true },
    );

  return (
    <div className="browser">
      <CategoryRail
        categories={taxonomy.categories}
        counts={counts}
        total={matching.length}
        current={category}
        language={language}
      />

      <section className="browser__list" aria-labelledby="types-heading">
        <h2 id="types-heading" className="visually-hidden">
          {t('findings.types')}
        </h2>
        <div className="search">
          <label htmlFor="type-search" className="search__label">
            {t('findings.search.label')}
          </label>
          <div className="search__control">
            <Icon name="search" />
            <input
              id="type-search"
              className="search__input"
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={t('findings.search.placeholder')}
              autoComplete="off"
              spellCheck={false}
            />
          </div>
        </div>
        <p className="browser__count" role="status">
          {query ? tp('findings.matching', visible.length, { query }) : tp('findings.count', visible.length)}
        </p>
        {visible.length === 0 && query ? (
          <div className="browser__empty">
            <p>{t('findings.noMatch', { query })}</p>
            <button type="button" className="button button--secondary button--small" onClick={() => setQuery('')}>
              {t('findings.clearSearch')}
            </button>
          </div>
        ) : (
          <TypeList
            types={visible}
            categories={taxonomy.categories}
            grouped={category === null}
            selected={selected?.code ?? null}
            language={language}
            marks={marks}
          />
        )}
      </section>

      {/* The detail scrolls on its own, so it must be reachable by keyboard (WCAG 2.1.1). */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex */}
      <div className="browser__detail" role="region" aria-label={t('findings.detail')} tabIndex={0}>
        {selected ? (
          <TypeDetail key={selected.code} type={selected} taxonomy={taxonomy} language={language} />
        ) : (
          <div className="detail detail--empty">
            <Icon name="doc" />
            <p>{t('findings.chooseType')}</p>
          </div>
        )}
      </div>
    </div>
  );
}
