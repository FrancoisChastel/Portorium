import { describe, expect, it } from 'vitest';
import { channelNamed, controlTypeNamed, headlineOf, settingsWords } from './wording';

const DOCUMENT = {
  languages: { enabled: ['en', 'fr', 'pt'], default: 'en' },
  labels: {
    channels: {
      orange: {
        name: { en: 'Orange channel', fr: 'Circuit orange' },
        instruction: { en: 'Check the documents before release', fr: 'Contrôlez les documents avant la mainlevée' },
      },
    },
    control_types: {
      scanner: { name: { en: 'Scanner inspection', fr: 'Contrôle au scanner' }, instruction: { en: 'Scan the goods', fr: 'Scannez les marchandises' } },
    },
  },
};

describe('the words of the settings', () => {
  const words = settingsWords(DOCUMENT);

  it('name a channel and say what it asks, in the reader language', () => {
    expect(channelNamed(words, 'orange', 'fr')).toEqual({
      code: 'orange',
      name: 'Circuit orange',
      instruction: 'Contrôlez les documents avant la mainlevée',
      nameLang: 'fr',
      instructionLang: 'fr',
    });
    expect(controlTypeNamed(words, 'scanner', 'en').instruction).toBe('Scan the goods');
  });

  it('fall back to the default language when the reader language has no text, and say so', () => {
    const fallback = channelNamed(words, 'orange', 'pt');
    expect([fallback.name, fallback.nameLang]).toEqual(['Orange channel', 'en']);
  });

  it('show a code the settings do not label as it is', () => {
    const unlabelled = { instruction: null, nameLang: null, instructionLang: null };
    expect(controlTypeNamed(words, 'drone', 'en')).toEqual({ code: 'drone', name: 'drone', ...unlabelled });
    expect(channelNamed(null, 'red', 'en')).toEqual({ code: 'red', name: 'red', ...unlabelled });
  });

  it('refuse a document of another shape', () => {
    expect(settingsWords(null)).toBeNull();
    expect(settingsWords({ languages: { default: 'en' }, labels: { channels: { red: { name: 'Red' } } } })).toBeNull();
    expect(settingsWords({ languages: { default: 'en' }, labels: {} })).toEqual({
      defaultLanguage: 'en',
      channels: {},
      controlTypes: {},
    });
  });
});

describe('what the officer is told to do', () => {
  const words = settingsWords(DOCUMENT);
  const orange = channelNamed(words, 'orange', 'en');
  const scanner = controlTypeNamed(words, 'scanner', 'en');

  it('leads with the control to perform, and with the release for the default channel', () => {
    expect(headlineOf(orange, scanner, false)).toEqual({ text: 'Scan the goods', lang: 'en' });
    expect(headlineOf(orange, scanner, true)).toEqual({ text: 'Check the documents before release', lang: 'en' });
  });

  it('falls back to what the settings say, then to the names', () => {
    const unlabelled = controlTypeNamed(words, 'drone', 'en');
    expect(headlineOf(orange, unlabelled, false).text).toBe('Check the documents before release');
    expect(headlineOf(channelNamed(null, 'red', 'en'), unlabelled, false)).toEqual({ text: 'red · drone', lang: null });
  });
});
