/**
 * TEMPLATE MODULE - copy to `src/modules/<id>/` (id = backend plugin name) and rename.
 * The leading underscore makes the registry and i18n ignore this folder.
 *
 * Contract: src/core/registry/types.ts (FrontendModule). Everything is optional except `id`.
 */
import { defineModule } from '@/core/registry/types'
import { TemplateReviewer } from './TemplateReviewer'
import { TemplateSettings } from './TemplateSettings'
import { TemplateWidget } from './TemplateWidget'

export default defineModule({
  id: 'template',
  nav: [{ id: 'template', to: '/template', label: 'template:nav.title', icon: 'note', group: 'record', order: 100 }],
  routes: [
    // lazy routes keep the start bundle small (pages load on first visit)
    { path: 'template', lazy: () => import('./TemplatePage').then((m) => ({ Component: m.default })) },
    { path: 'template/:entryId', lazy: () => import('./TemplatePage').then((m) => ({ Component: m.default })) },
  ],
  quickCapture: [{ id: 'template-entry', label: 'template:quick.label', description: 'template:quick.hint', icon: 'plus', to: '/template?new=1' }],
  dashboardWidgets: [{ id: 'template-latest', label: 'template:widget.title', order: 900, component: TemplateWidget }],
  settingsPanels: [{ id: 'template', label: 'template:settings.title', order: 900, component: TemplateSettings }],
  captureReviewers: [{ kind: 'template.entries', component: TemplateReviewer }],
})
