import { useTranslation } from 'react-i18next'

/** Settings panel (a tab under Einstellungen). Store values server-side via PUT /api/v1/settings/user
 *  with module-prefixed keys, e.g. `{ values: { 'template.show_values': true } }`. */
export function TemplateSettings() {
  const { t } = useTranslation('template')
  return <p className="muted small">{t('settings.hint')}</p>
}
