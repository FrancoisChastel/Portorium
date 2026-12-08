import { describe, expect, it } from 'vitest';
import { catalogues, LANGUAGES, translate, translatePlural, type MessageKey } from './catalogue';
import en from './en.json';
import fr from './fr.json';

const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((match) => match[1]).sort();

describe('the message catalogues', () => {
  it('have exactly the same keys in English and French', () => {
    expect(Object.keys(fr).sort()).toEqual(Object.keys(en).sort());
  });

  it('have no empty message', () => {
    for (const lang of LANGUAGES) {
      const empty = Object.entries(catalogues[lang]).filter(([, text]) => text.trim() === '');
      expect(empty, lang).toEqual([]);
    }
  });

  it('use the same placeholders in both languages', () => {
    const different = (Object.keys(en) as MessageKey[]).filter(
      (key) => placeholders(en[key]).join() !== placeholders(catalogues.fr[key]).join(),
    );
    expect(different).toEqual([]);
  });

  it('give every plural an "other" form', () => {
    const singular = Object.keys(en).filter((key) => key.endsWith('.one'));
    const missing = singular.filter((key) => !(key.replace(/\.one$/, '.other') in en));
    expect(singular.length).toBeGreaterThan(0);
    expect(missing).toEqual([]);
  });

  it('keep French typography: no plain space before a colon or a guillemet', () => {
    const plain = Object.entries(fr).filter(([, text]) => / [:;?!»]|« /.test(text));
    expect(plain).toEqual([]);
  });
});

describe('translate', () => {
  it('fills placeholders and leaves unknown ones visible', () => {
    expect(translate('en', 'versions.name', { version: 2 })).toBe('Version 2');
    expect(translate('en', 'versions.name')).toBe('Version {version}');
  });

  it('chooses the plural form by language', () => {
    expect(translatePlural('en', 'versions.types', 1)).toBe('1 type');
    expect(translatePlural('en', 'versions.types', 0)).toBe('0 types');
    expect(translatePlural('fr', 'versions.categories', 0)).toBe('0 catégorie');
    expect(translatePlural('fr', 'versions.categories', 10)).toBe('10 catégories');
  });
});
