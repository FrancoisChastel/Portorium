import { Link, useSearchParams } from 'react-router';
import { useT } from '../../i18n/I18nProvider';
import { isLineLevel, textIn, type Category, type FindingType } from '../../lib/taxonomy';
import { ChangeTag, InfractionBadge, LineMarker } from './badges';
import { FOCUS_IF_STACKED, PARAM, withParams } from './params';
import './type-list.css';

interface TypeListProps {
  readonly types: readonly FindingType[];
  readonly categories: readonly Category[];
  readonly grouped: boolean;
  readonly selected: string | null;
  readonly language: string;
  readonly marks?: ReadonlyMap<string, 'added' | 'changed'> | undefined;
}

export function TypeList({ types, categories, grouped, selected, language, marks }: TypeListProps) {
  if (!grouped) {
    return <Rows types={types} selected={selected} language={language} marks={marks} />;
  }
  const groups = categories
    .map((category) => ({ category, types: types.filter((type) => type.category === category.code) }))
    .filter((group) => group.types.length > 0);
  return (
    <ul role="list" className="type-groups">
      {groups.map(({ category, types: inGroup }) => (
        <li key={category.code}>
          <h3 className="type-groups__title" id={`group-${category.code}`}>
            {textIn(category.label, language)} <span className="mono">{category.code}</span>
          </h3>
          <Rows types={inGroup} selected={selected} language={language} marks={marks} labelledBy={`group-${category.code}`} />
        </li>
      ))}
    </ul>
  );
}

interface RowsProps {
  readonly types: readonly FindingType[];
  readonly selected: string | null;
  readonly language: string;
  readonly marks?: ReadonlyMap<string, 'added' | 'changed'> | undefined;
  readonly labelledBy?: string;
}

function Rows({ types, selected, language, marks, labelledBy }: RowsProps) {
  const t = useT();
  const [params] = useSearchParams();
  return (
    <ul role="list" className="type-list" aria-labelledby={labelledBy}>
      {types.map((type) => {
        const mark = marks?.get(type.code);
        return (
          <li key={type.code}>
            <Link
              className="type-row"
              id={`row-${type.code}`}
              to={{ search: withParams(params, { [PARAM.type]: type.code }) }}
              state={FOCUS_IF_STACKED}
              aria-current={type.code === selected ? 'true' : undefined}
            >
              <span className="type-row__code mono">{type.code}</span>
              <span className="type-row__label">
                {textIn(type.label, language)}
                {mark ? <ChangeTag mark={mark} /> : null}
              </span>
              <span className="type-row__badges">
                <InfractionBadge type={type} compact />
                {isLineLevel(type) ? <LineMarker /> : null}
              </span>
            </Link>
          </li>
        );
      })}
      {types.length === 0 ? <li className="type-list__none">{t('findings.noneInCategory')}</li> : null}
    </ul>
  );
}
