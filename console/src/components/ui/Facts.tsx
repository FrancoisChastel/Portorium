import type { ReactNode } from 'react';

export interface Fact {
  readonly label: string;
  readonly value: ReactNode;
  /** Counts are set in the monospaced figures, like the concept's strips. */
  readonly number?: boolean;
}

/** Facts in one ruled strip, label above value. */
export function Facts({ facts, label }: { facts: readonly Fact[]; label: string }) {
  return (
    <dl className="facts" aria-label={label}>
      {facts.map((fact) => (
        <div key={fact.label}>
          <dt>{fact.label}</dt>
          <dd className={fact.number ? 'facts__number' : undefined}>{fact.value}</dd>
        </div>
      ))}
    </dl>
  );
}
