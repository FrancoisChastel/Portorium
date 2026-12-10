import { useT } from '../../i18n/I18nProvider';

/** The numbers of the points to check that looked at this part of the declaration. */
export function Marks({ numbers }: { numbers: readonly number[] | undefined }) {
  const t = useT();
  if (!numbers || numbers.length === 0) {
    return null;
  }
  return (
    <span className="marks">
      <span className="visually-hidden">{t('check.markedBy', { points: numbers.join(', ') })}</span>
      {numbers.map((number) => (
        <span key={number} className="mark" aria-hidden="true">
          {number}
        </span>
      ))}
    </span>
  );
}
