/** Route `/vitals/integrations`: the integrations panel as a page (also a tab under Einstellungen). */
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { AreaNavButton, Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { IntegrationsPanel } from './IntegrationsPanel'

export default function IntegrationsPage() {
  const { t } = useTranslation('vitals')
  const { person } = useActivePerson()
  useTheaContext({ module: 'vitals', screen: 'integrations', personId: person?.id ?? null, viewText: `${t('nav.title')} › ${t('nav.integrations')}` })
  return (
    <Page
      title={t('integrations.title')}
      breadcrumb={
        <>
          <Link to="/vitals">{t('nav.title')}</Link> › {t('nav.integrations')}
        </>
      }
    >
      <AreaNavButton>{t('nav.chooseType')}</AreaNavButton>
      <IntegrationsPanel />
    </Page>
  )
}
