/**
 * Illness episodes ("Krankheitsepisoden"): fever curve, symptoms, administrations (record only).
 * Backend plugin `episodes` (`/api/v1/episodes`).
 */
import { defineModule } from '@/core/registry/types'
import { EpisodeWidget } from './EpisodeWidget'
import { AdministrationSheet, FeverSheet, SymptomSheet } from './QuickSheets'

export default defineModule({
  id: 'episodes',
  nav: [{ id: 'episodes', to: '/episodes', label: 'episodes:nav.title', icon: 'thermometer', group: 'measurements', order: 30 }],
  routes: [
    { path: 'episodes', lazy: () => import('./EpisodesPage').then((m) => ({ Component: m.default })) },
    { path: 'episodes/:episodeId', lazy: () => import('./EpisodePage').then((m) => ({ Component: m.default })) },
  ],
  quickCapture: [
    { id: 'episodes-fever', label: 'episodes:quick.fever', description: 'episodes:quick.feverHint', icon: 'thermometer', order: 20, sheet: FeverSheet },
    {
      id: 'episodes-administration',
      label: 'episodes:quick.administration',
      description: 'episodes:quick.administrationHint',
      icon: 'pill',
      order: 21,
      sheet: AdministrationSheet,
    },
    { id: 'episodes-symptom', label: 'episodes:quick.symptom', description: 'episodes:quick.symptomHint', icon: 'note', order: 22, sheet: SymptomSheet },
  ],
  dashboardWidgets: [{ id: 'episodes-active', label: 'episodes:widget.title', order: 30, component: EpisodeWidget }],
})
