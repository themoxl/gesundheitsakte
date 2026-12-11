/**
 * Vital signs ("Vitalwerte"): quick capture, charts per type, table import, Apple Health, integrations.
 * Backend plugin `vitals` (`/api/v1/vitals`); measurements live in the core observation table.
 */
import { defineModule } from '@/core/registry/types'
import { IntegrationsPanel } from './IntegrationsPanel'
import { BloodPressureSheet, PulseSheet, Spo2Sheet, TemperatureSheet, WeightSheet } from './QuickSheets'
import { useBpSubtitle, usePulseSubtitle, useSpo2Subtitle, useTemperatureSubtitle, useWeightSubtitle } from './tileSubtitle'
import { TypeNav } from './TypeNav'
import { VitalsWidget } from './VitalsWidget'

export default defineModule({
  id: 'vitals',
  nav: [{ id: 'vitals', to: '/vitals', matchPaths: ['/ecg', '/trends'], label: 'vitals:nav.mainTitle', icon: 'heart', group: 'measurements', order: 20 }],
  areaNav: { path: '/vitals', paths: ['/ecg', '/trends'], persistent: true, label: 'vitals:nav.mainTitle', component: TypeNav },
  routes: [
    { path: 'vitals', lazy: () => import('./VitalsPage').then((m) => ({ Component: m.default })) },
    { path: 'vitals/import', lazy: () => import('./ImportPage').then((m) => ({ Component: m.default })) },
    { path: 'vitals/integrations', lazy: () => import('./IntegrationsPage').then((m) => ({ Component: m.default })) },
    { path: 'vitals/:type', lazy: () => import('./TypePage').then((m) => ({ Component: m.default })) },
  ],
  quickCapture: [
    { id: 'vitals-bp', label: 'vitals:quick.bp', description: 'vitals:quick.bpHint', icon: 'heart', order: 10, sheet: BloodPressureSheet, useSubtitle: useBpSubtitle },
    { id: 'vitals-weight', label: 'vitals:quick.weight', description: 'vitals:quick.weightHint', icon: 'user', order: 11, sheet: WeightSheet, useSubtitle: useWeightSubtitle },
    { id: 'vitals-temperature', label: 'vitals:quick.temperature', description: 'vitals:quick.temperatureHint', icon: 'thermometer', order: 12, sheet: TemperatureSheet, useSubtitle: useTemperatureSubtitle },
    { id: 'vitals-spo2', label: 'vitals:quick.spo2', description: 'vitals:quick.spo2Hint', icon: 'activity', order: 13, sheet: Spo2Sheet, useSubtitle: useSpo2Subtitle },
    { id: 'vitals-pulse', label: 'vitals:quick.pulse', description: 'vitals:quick.pulseHint', icon: 'activity', order: 14, sheet: PulseSheet, useSubtitle: usePulseSubtitle },
  ],
  dashboardWidgets: [{ id: 'vitals-latest', label: 'vitals:widget.title', order: 20, component: VitalsWidget }],
  settingsPanels: [{ id: 'vitals-integrations', label: 'vitals:integrations.title', order: 50, component: IntegrationsPanel }],
})
