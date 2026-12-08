import { nameOf } from './people';

/** A person as the API names them: their name when known, and always their subject. */
export function PersonName({ subject }: { subject: string }) {
  const name = nameOf(subject);
  if (!name) {
    return <code className="person-name__subject">{subject}</code>;
  }
  return (
    <span className="person-name">
      {name} <code className="person-name__subject">{subject}</code>
    </span>
  );
}
