import { LANGUAGES, type Lang } from '../../i18n/catalogue';
import { useI18n } from '../../i18n/I18nProvider';

/** Each language is named in itself, so anyone can find their own. */
const NAMES: Readonly<Record<Lang, string>> = { en: 'English', fr: 'Français' };

export function LanguageSwitch() {
  const { lang, setLang, t } = useI18n();
  return (
    <div className="segmented" role="group" aria-label={t('language.label')}>
      {LANGUAGES.map((code) => (
        <button
          key={code}
          type="button"
          lang={code}
          aria-pressed={code === lang}
          aria-label={NAMES[code]}
          title={NAMES[code]}
          onClick={() => setLang(code)}
        >
          {code.toUpperCase()}
        </button>
      ))}
    </div>
  );
}
