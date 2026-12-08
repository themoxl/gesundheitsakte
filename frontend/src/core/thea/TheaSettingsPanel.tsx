/**
 * Einstellungen › Thea (thea.md §8 "Vorlieben"): on/off, figure, colour world, motion, layout (per device),
 * statements per module, AI statements and proactive local AI (server, per user), reset hidden statements.
 */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { modules } from '@/core/registry'
import { Button, Checkbox, useToast } from '@/core/ui'
import { CONCEPT_IDS, CONCEPTS, PALETTE_IDS, PALETTES } from './palettes'
import { TheaGhost } from './TheaGhost'
import { useThea } from './TheaRoot'
import type { TheaSettings } from './types'
import './thea.css'

export function TheaSettingsPanel() {
  const { t } = useTranslation('thea')
  const thea = useThea()
  const toast = useToast()
  const [error, setError] = useState<string | null>(null)
  const settings = thea.settings
  const save = async (patch: Partial<TheaSettings>) => {
    setError(null)
    try {
      await thea.saveSettings(patch)
      toast(t('common:state.saved'))
    } catch {
      setError(t('settings.saveFailed'))
    }
  }
  const moduleItems = modules
    .filter((m) => (m.nav ?? []).length > 0 && m.id !== 'settings')
    .map((m) => ({ id: m.id, label: t(m.nav![0].label, { defaultValue: m.id }) }))
  return (
    <div className="thea-settings">
      <section className="settings-section">
        <h3>{t('settings.title')}</h3>
        <p className="tiny muted section-hint">{t('settings.intro')}</p>
        <Checkbox label={t('settings.enabled')} checked={settings.enabled} onChange={(e) => void save({ enabled: e.target.checked })} />
      </section>
      <section className="settings-section">
        <h4>{t('settings.concept')}</h4>
        <div className="thea-choice-grid" role="radiogroup" aria-label={t('settings.concept')}>
          {CONCEPT_IDS.map((id) => (
            <button
              key={id}
              type="button"
              role="radio"
              aria-checked={thea.prefs.concept === id}
              className="thea-choice"
              onClick={() => thea.updatePrefs({ concept: id })}
            >
              <TheaGhost concept={id} size={40} motion={false} palette={thea.prefs.palette} />
              <span>
                {CONCEPTS[id].name}
                <small>{t(`settings.concepts.${id}`, { defaultValue: CONCEPTS[id].description })}</small>
              </span>
            </button>
          ))}
        </div>
        <h4>{t('settings.palette')}</h4>
        <div className="thea-choice-grid" role="radiogroup" aria-label={t('settings.palette')}>
          {PALETTE_IDS.map((id) => (
            <button
              key={id}
              type="button"
              role="radio"
              aria-checked={thea.prefs.palette === id}
              className="thea-choice"
              onClick={() => thea.updatePrefs({ palette: id })}
            >
              <span className="design-swatch" data-design-swatch={id} aria-hidden="true" />
              <span>
                {PALETTES[id].name}
                <small>{PALETTES[id].tones}</small>
              </span>
            </button>
          ))}
        </div>
        <Checkbox label={t('settings.motion')} checked={thea.prefs.motion} onChange={(e) => thea.updatePrefs({ motion: e.target.checked })} />
        <Checkbox
          label={t('settings.float')}
          checked={thea.prefs.layout === 'float'}
          onChange={(e) => thea.updatePrefs({ layout: e.target.checked ? 'float' : 'dock' })}
        />
        <p className="tiny muted section-hint">{t('settings.deviceHint')}</p>
      </section>
      <section className="settings-section">
        <h4>{t('settings.modules')}</h4>
        <p className="tiny muted section-hint">{t('settings.modulesHint')}</p>
        <ul className="thea-module-list">
          {moduleItems.map((item) => (
            <li key={item.id}>
              <Checkbox
                label={item.label}
                checked={settings.modules[item.id] !== false}
                onChange={(e) => void save({ modules: { ...settings.modules, [item.id]: e.target.checked } })}
              />
            </li>
          ))}
        </ul>
      </section>
      <section className="settings-section">
        <h4>{t('settings.ai')}</h4>
        <Checkbox label={t('settings.aiStatements')} checked={settings.aiStatements} onChange={(e) => void save({ aiStatements: e.target.checked })} />
        <p className="tiny muted section-hint">{t('settings.aiStatementsHint')}</p>
        <Checkbox
          label={t('settings.proactiveAi')}
          checked={settings.proactiveAi}
          disabled={!settings.aiStatements}
          onChange={(e) => void save({ proactiveAi: e.target.checked })}
        />
        <p className="tiny muted section-hint">{t('settings.proactiveAiHint')}</p>
      </section>
      <section className="settings-section">
        <h4>{t('settings.dismissed')}</h4>
        <p className="tiny muted section-hint">{t('settings.dismissedHint', { count: thea.dismissed.size })}</p>
        <Button
          size="small"
          onClick={() =>
            void thea
              .resetDismissed()
              .then(() => toast(t('settings.dismissedReset')))
              .catch(() => setError(t('settings.saveFailed')))
          }
        >
          {t('settings.resetDismissed')}
        </Button>
      </section>
      {error && <p className="field-error">{error}</p>}
    </div>
  )
}
