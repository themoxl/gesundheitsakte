import { defineModule } from '@/core/registry/types'
import { HomeAssistantSettingsPanel } from './SettingsPanel'

export default defineModule({
  id: 'home_assistant',
  nav: [{ id: 'home_assistant', to: '/home-assistant', label: 'home_assistant:nav.title', icon: 'home', group: 'admin', order: 65 }],
  routes: [{ path: 'home-assistant', lazy: () => import('./HomeAssistantPage').then((m) => ({ Component: m.default })) }],
  settingsPanels: [{ id: 'home-assistant', label: 'home_assistant:nav.title', order: 70, component: HomeAssistantSettingsPanel }],
})
