/**
 * i18n (react-i18next). German default, English second.
 *
 * Namespaces are discovered automatically: `src/core/<ns>/i18n/{de,en}.json` and
 * `src/modules/<ns>/i18n/{de,en}.json` (folder name = namespace; folders starting with `_` are skipped).
 * Use `useTranslation('<ns>')` or keys with prefix `'<ns>:key'`. Shared strings live in namespace `common`.
 */
import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'

export const LANGUAGES = ['de', 'en'] as const
export type Language = (typeof LANGUAGES)[number]
const STORAGE_KEY = 'gesundheitsakte.lang'

type Json = Record<string, unknown>

export function buildResources(files: Record<string, Json>): Record<string, Record<string, Json>> {
  const resources: Record<string, Record<string, Json>> = {}
  for (const [path, json] of Object.entries(files)) {
    const match = /\/([^/]+)\/i18n\/([a-z]{2})\.json$/.exec(path)
    if (!match || match[1].startsWith('_')) continue
    const [, ns, lang] = match
    resources[lang] ??= {}
    resources[lang][ns] = json
  }
  return resources
}

const files = import.meta.glob<Json>(['../*/i18n/*.json', '../../modules/*/i18n/*.json'], {
  eager: true,
  import: 'default',
})
const resources = buildResources(files)

function storedLanguage(): Language {
  try {
    const value = localStorage.getItem(STORAGE_KEY)
    if (value === 'de' || value === 'en') return value
  } catch {
    /* storage blocked */
  }
  return 'de'
}

void i18n.use(initReactI18next).init({
  resources,
  lng: storedLanguage(),
  fallbackLng: 'de',
  supportedLngs: LANGUAGES,
  defaultNS: 'common',
  ns: Object.keys(resources.de ?? {}),
  interpolation: { escapeValue: false },
  returnNull: false,
})
document.documentElement.lang = i18n.language

/** Switch UI language (persisted per device; the server setting `language` is synced by the settings page). */
export function setLanguage(lang: Language): void {
  void i18n.changeLanguage(lang)
  document.documentElement.lang = lang
  try {
    localStorage.setItem(STORAGE_KEY, lang)
  } catch {
    /* storage blocked: valid until reload */
  }
}

/** Locale for Intl formatting of numbers/dates. */
export function uiLocale(): string {
  return i18n.language === 'en' ? 'en-GB' : 'de-DE'
}

export default i18n
