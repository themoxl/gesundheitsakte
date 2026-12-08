import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { Icon } from '@/core/ui'

export function HomeAssistantSettingsPanel() {
  const { t } = useTranslation('home_assistant')
  return (
    <section className="settings-section">
      <h3>{t('nav.title')}</h3>
      <p className="small muted section-hint">{t('intro')}</p>
      <Link className="btn primary" to="/home-assistant"><Icon name="home" />{t('openSetup')}</Link>
    </section>
  )
}
