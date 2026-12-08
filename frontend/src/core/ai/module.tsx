/** AI layer: settings tab "KI" (providers, Nur lokal, task defaults, usage log). Loaded on demand. */
import { lazy, Suspense } from 'react'
import { useTranslation } from 'react-i18next'
import { defineModule } from '@/core/registry/types'
import { LoadingLine } from '@/core/ui'

const Panel = lazy(() => import('./AiSettingsPanel'))

function AiSettings() {
  const { t } = useTranslation()
  return (
    <Suspense fallback={<LoadingLine label={t('common:state.loading')} />}>
      <Panel />
    </Suspense>
  )
}

export default defineModule({
  id: 'ai',
  settingsPanels: [{ id: 'ai', label: 'ai:settings.title', order: 20, component: AiSettings }],
})
