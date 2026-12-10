/** What a declaration number may hold (`Identifier` in `declarations/models.py`). */
const IDENTIFIER = /^[A-Za-z0-9][A-Za-z0-9._/:-]{0,63}$/;

/** Whether `text` can be the start of a declaration number, and so worth searching for. */
export function isIdentifierPrefix(text: string): boolean {
  return IDENTIFIER.test(text);
}

/**
 * The console's address of a declaration, its number encoded whole: a number may hold `/`, and a
 * part such as `..` must not be read as a step in the path.
 */
export function declarationPath(id: string): string {
  return `/declarations/${encodeURIComponent(id)}`;
}
