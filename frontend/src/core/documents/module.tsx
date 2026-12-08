import { lazy, Suspense, type ComponentType, type LazyExoticComponent } from 'react'
import { useTranslation } from 'react-i18next'
import { defineModule } from '@/core/registry/types'
import { LoadingLine } from '@/core/ui'

/** Settings panels load lazily so their code stays out of the main bundle. */
function lazyPanel(Component: LazyExoticComponent<ComponentType>): ComponentType {
  return function LazyPanel() {
    const { t } = useTranslation()
    return (
      <Suspense fallback={<LoadingLine label={t('common:state.loading')} />}>
        <Component />
      </Suspense>
    )
  }
}

const DocumentSettingsPanel = lazyPanel(lazy(() => import('./DocumentSettingsPanel')))
const ExportBackupPanel = lazyPanel(lazy(() => import('./ExportBackupPanel')))

export default defineModule({
  id: 'documents',
  nav: [{ id: 'documents', to: '/documents', label: 'documents:nav.title', icon: 'document', group: 'record', order: 10 }],
  routes: [
    { path: 'documents', lazy: () => import('./DocumentsPage').then((m) => ({ Component: m.default })) },
    { path: 'documents/:id', lazy: () => import('./DocumentDetailPage').then((m) => ({ Component: m.default })) },
  ],
  settingsPanels: [
    { id: 'documents-ocr', label: 'documents:settings.ocrInbox', order: 40, adminOnly: true, component: DocumentSettingsPanel },
    { id: 'documents-backup', label: 'documents:settings.exportBackup', order: 90, adminOnly: true, component: ExportBackupPanel },
  ],
})
