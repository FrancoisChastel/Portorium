import { useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router';
import { ApiProblem } from '../../api/problems';
import { useSignedIn } from '../../auth/SessionProvider';
import { ChannelMark } from '../../components/ui/ChannelMark';
import { Icon } from '../../components/ui/Icon';
import { InspectionStatus } from '../../components/ui/InspectionStatus';
import { PageHeading } from '../../components/ui/PageHeading';
import { Said } from '../../components/ui/Said';
import { Loading, ProblemView } from '../../components/ui/StateViews';
import { Waited } from '../../components/ui/Waited';
import type { MessageKey } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';
import { declarationPath } from '../../lib/identifiers';
import { FROM_WAITING_LIST } from '../declarations/arrival';
import { useWords } from '../labels/queries';
import { useOpenSearch } from '../search/SearchProvider';
import { useMyDrafts, useStartNext, useWaiting } from './queries';
import './home.css';

const MORNING_ENDS = 12;
const AFTERNOON_ENDS = 18;

function greetingOf(hour: number): MessageKey {
  if (hour < MORNING_ENDS) {
    return 'home.greeting.morning';
  }
  return hour < AFTERNOON_ENDS ? 'home.greeting.afternoon' : 'home.greeting.evening';
}

/**
 * The officer's home: the declarations waiting for an inspection, oldest first and without any
 * reason or count of reasons, with "start next" as the one main action (ADR 0013); a way to find
 * a declaration; and the officer's own inspections in progress.
 */
export function OfficerHome() {
  const { t, tp } = useI18n();
  const person = useSignedIn();
  const waiting = useWaiting();
  const total = waiting.data?.total ?? waiting.data?.items.length ?? 0;
  return (
    <div className="page home">
      <title>{`${t('nav.home')} · Portorium`}</title>
      <header className="page-header">
        <div>
          <PageHeading>{t(greetingOf(new Date().getHours()), { name: person.name })}</PageHeading>
          <p className="page-sub" role="status">
            {waiting.isSuccess ? (total > 0 ? tp('home.lede', total) : t('home.lede.none')) : t('home.lede.loading')}
          </p>
        </div>
      </header>
      <div className="home__grid">
        <WaitingList />
        <div className="home__side">
          <FindDeclaration />
          <MyInspections />
        </div>
      </div>
    </div>
  );
}

function StartNext() {
  const { t } = useI18n();
  const navigate = useNavigate();
  const start = useStartNext();
  const nothingLeft = start.error instanceof ApiProblem && start.error.code === 'nothing_waiting';
  return (
    <div className="start-next">
      <button
        type="button"
        className="button button--primary start-next__button"
        disabled={start.isPending}
        onClick={() => start.mutate(undefined, { onSuccess: (opened) => void navigate(`/inspections/${opened.id}`) })}
      >
        {start.isPending ? t('home.starting') : t('home.startNext')}
        <Icon name="arrowRight" />
      </button>
      <span className="start-next__help">{t('home.startNext.help')}</span>
      {nothingLeft ? (
        <p className="start-next__note" role="status">
          {t('home.nothingLeft')}
        </p>
      ) : null}
      {start.isError && !nothingLeft ? <ProblemView error={start.error} /> : null}
    </div>
  );
}

function WaitingList() {
  const { t } = useI18n();
  const words = useWords();
  const waiting = useWaiting();
  const items = waiting.data?.items ?? [];
  const total = waiting.data?.total ?? items.length;
  let body;
  if (waiting.isPending || !words.ready) {
    body = <Loading label={t('home.loading')} />;
  } else if (waiting.isError) {
    body = <ProblemView error={waiting.error} onRetry={() => void waiting.refetch()} />;
  } else if (items.length === 0) {
    body = (
      <div className="worklist__empty">
        <Icon name="check" />
        <p>
          <strong>{t('home.empty.title')}</strong> {t('home.empty.body')}
        </p>
      </div>
    );
  } else {
    body = (
      <>
        <ol className="worklist__rows" aria-labelledby="waiting-heading">
          {items.map((item) => (
            <li key={item.declaration_id}>
              <Link className="work-row" to={declarationPath(item.declaration_id)} state={FROM_WAITING_LIST}>
                <span className="work-row__do">
                  <span className="work-row__verb">
                    <Said said={words.headline(item.channel, item.control_type, item.channel_rank)} />
                  </span>
                  <ChannelMark rank={item.channel_rank} name={words.channel(item.channel)} />
                </span>
                <span className="work-row__id">
                  <span className="mono">{item.declaration_id}</span>
                  <span className="work-row__meta">{t('home.row.meta', { version: item.declaration_version, office: item.office })}</span>
                </span>
                <span className="work-row__since">
                  <Icon name="clock" />
                  <span className="visually-hidden">{t('home.row.waiting')}</span>
                  {item.waiting_since ? <Waited since={item.waiting_since} /> : '—'}
                </span>
                <Icon name="chevron" className="work-row__go" />
              </Link>
            </li>
          ))}
        </ol>
        {total > items.length ? <p className="worklist__more">{t('home.more', { shown: items.length, total })}</p> : null}
      </>
    );
  }
  return (
    <section className="card worklist" aria-labelledby="waiting-heading">
      <header className="worklist__header">
        <div>
          <h2 className="card-title" id="waiting-heading">
            {t('home.waiting')}
          </h2>
          <p className="worklist__lede">{t('home.waiting.lede')}</p>
        </div>
        {items.length > 0 ? <StartNext /> : null}
      </header>
      {body}
    </section>
  );
}

function FindDeclaration() {
  const { t } = useI18n();
  const openSearch = useOpenSearch();
  const [number, setNumber] = useState('');
  if (!openSearch) {
    return null;
  }
  const submit = (event: FormEvent) => {
    event.preventDefault();
    openSearch(number.trim());
  };
  return (
    <section className="card find" aria-labelledby="find-heading">
      <h2 className="card-title" id="find-heading">
        {t('home.find')}
      </h2>
      <form className="find__form" role="search" onSubmit={submit}>
        <label className="visually-hidden" htmlFor="find-number">
          {t('search.label')}
        </label>
        <input
          id="find-number"
          className="input mono"
          type="text"
          autoComplete="off"
          spellCheck={false}
          placeholder={t('search.label')}
          value={number}
          onChange={(event) => setNumber(event.target.value)}
        />
        <button type="submit" className="button button--secondary">
          <Icon name="search" />
          <span className="visually-hidden">{t('home.find.submit')}</span>
        </button>
      </form>
      <p className="find__help">{t('home.find.help')}</p>
    </section>
  );
}

function MyInspections() {
  const { t } = useI18n();
  const mine = useMyDrafts();
  let body;
  if (mine.isPending) {
    body = <Loading label={t('home.mine.loading')} />;
  } else if (mine.error) {
    body = <ProblemView error={mine.error} onRetry={() => void mine.refetch()} />;
  } else if (mine.items.length === 0) {
    body = <p className="muted">{t('home.mine.none')}</p>;
  } else {
    body = (
      <>
      <ul role="list" className="mine__rows">
        {mine.items.map((item) =>
          item.inspection ? (
            <li key={item.inspection.id}>
              <Link className="mine-row" to={declarationPath(item.declaration_id)}>
                <span className="mono mine-row__id">{item.declaration_id}</span>
                <InspectionStatus status={item.inspection.status} />
                <span className="mine-row__since">
                  {t('home.mine.since')} <Waited since={item.inspection.updated_at} />
                </span>
              </Link>
            </li>
          ) : null,
        )}
      </ul>
      {mine.total > mine.items.length ? (
        <p className="worklist__more">{t('home.mine.more', { shown: mine.items.length, total: mine.total })}</p>
      ) : null}
      </>
    );
  }
  return (
    <section className="card mine" aria-labelledby="mine-heading">
      <h2 className="card-title" id="mine-heading">
        {t('home.mine')}
      </h2>
      {body}
    </section>
  );
}
