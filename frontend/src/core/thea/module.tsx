import { defineModule } from '@/core/registry/types'
import { TheaSettingsPanel } from './TheaSettingsPanel'

/** Thea registers only its settings tab; the dock itself is rendered by the shell (TheaRoot + TheaDock). */
export default defineModule({
  id: 'thea',
  settingsPanels: [{ id: 'thea', label: 'thea:settings.title', order: 30, component: TheaSettingsPanel }],
})
