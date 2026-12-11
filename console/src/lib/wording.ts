import { has, isRecord, isString, isText } from './guards';

/**
 * How the deployment's settings name each channel and control type, and what each tells the
 * officer to do, in the reader's language (ADR 0011). A code the settings do not label is shown
 * as it is.
 */
type LocalizedText = Readonly<Record<string, string>>;

interface Wording {
  readonly name: LocalizedText;
  readonly instruction: LocalizedText;
}

export interface SettingsWords {
  readonly defaultLanguage: string;
  readonly channels: Readonly<Record<string, Wording>>;
  readonly controlTypes: Readonly<Record<string, Wording>>;
}

export interface Named {
  readonly code: string;
  readonly name: string;
  /** What to do, or null when the settings do not say. */
  readonly instruction: string | null;
  /** The language each text is in, which may be the settings' default rather than the reader's;
   * null where the code stands in for a missing text. */
  readonly nameLang: string | null;
  readonly instructionLang: string | null;
}

/** A text, and the language it is in (null for a code, which has none). */
export interface Said {
  readonly text: string;
  readonly lang: string | null;
}

function isWordings(value: unknown): value is Record<string, Wording> {
  return isRecord(value) && Object.values(value).every((item) => has(item, { name: isText, instruction: isText }));
}

/** The labels of a settings document received from the API, or null when it has another shape. */
export function settingsWords(document: unknown): SettingsWords | null {
  if (!isRecord(document) || !isRecord(document.languages) || !isRecord(document.labels)) {
    return null;
  }
  const { default: defaultLanguage } = document.languages;
  const { channels, control_types: controlTypes } = document.labels;
  if (!isString(defaultLanguage) || !isWordings(channels ?? {}) || !isWordings(controlTypes ?? {})) {
    return null;
  }
  return {
    defaultLanguage,
    channels: (channels ?? {}) as Record<string, Wording>,
    controlTypes: (controlTypes ?? {}) as Record<string, Wording>,
  };
}

/** The text in the reader's language, else the default, else the first; and which it was. */
function inLanguage(text: LocalizedText, language: string, fallback: string): Said | null {
  const found = [language, fallback, ...Object.keys(text)].find((candidate) => text[candidate] !== undefined);
  return found === undefined ? null : { text: text[found] ?? '', lang: found };
}

function named(wording: Wording | undefined, code: string, language: string, fallback: string): Named {
  const name = wording ? inLanguage(wording.name, language, fallback) : null;
  const instruction = wording ? inLanguage(wording.instruction, language, fallback) : null;
  return {
    code,
    name: name?.text ?? code,
    instruction: instruction?.text ?? null,
    nameLang: name?.lang ?? null,
    instructionLang: instruction?.lang ?? null,
  };
}

export function nameOf(named: Named): Said {
  return { text: named.name, lang: named.nameLang };
}

export function channelNamed(words: SettingsWords | null, code: string, language: string): Named {
  return named(words?.channels[code], code, language, words?.defaultLanguage ?? language);
}

export function controlTypeNamed(words: SettingsWords | null, code: string, language: string): Named {
  return named(words?.controlTypes[code], code, language, words?.defaultLanguage ?? language);
}

/**
 * What the officer is told to do, as one sentence (principle "say what to do, then why"): the
 * channel's instruction for the policy's default channel, which releases the goods, otherwise
 * the control type's; and the names when the settings say neither.
 */
export function headlineOf(channel: Named, controlType: Named, isDefaultChannel: boolean): Said {
  const said = (named: Named): Said | null =>
    named.instruction === null ? null : { text: named.instruction, lang: named.instructionLang };
  const first = isDefaultChannel ? said(channel) : said(controlType);
  return first ?? said(channel) ?? said(controlType) ?? { text: `${channel.name} · ${controlType.name}`, lang: null };
}
