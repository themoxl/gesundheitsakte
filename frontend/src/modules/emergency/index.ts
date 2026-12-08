/**
 * Emergency overview (Notfallübersicht): sections of all modules via the summary contract, own emergency
 * fields, printable page and an opt-in offline copy per person on this device.
 */
import { queryClient } from '@/core/api'
import { defineModule } from '@/core/registry/types'
import { installOfflineLogoutWatch } from './offline'

// Delete offline copies on logout / expired session (runs once at app start; tests use their own client).
const marker = '__gaEmergencyLogoutWatch'
const scope = globalThis as unknown as Record<string, boolean | undefined>
if (!scope[marker]) {
  scope[marker] = true
  installOfflineLogoutWatch(queryClient)
}

export default defineModule({
  id: 'emergency',
  nav: [{ id: 'emergency', to: '/emergency', label: 'emergency:nav.title', icon: 'alert', group: 'record', order: 5 }],
  routes: [
    { path: 'emergency', lazy: () => import('./EmergencyPage').then((m) => ({ Component: m.default })) },
    { path: 'emergency/print', lazy: () => import('./PrintPage').then((m) => ({ Component: m.default })) },
  ],
  quickCapture: [
    { id: 'emergency', label: 'emergency:quick.label', description: 'emergency:quick.hint', icon: 'alert', order: 90, to: '/emergency' },
  ],
})
