/**
 * "Modell je Aufgabe": Thea-Gespräch, Erfassung (Text), Erfassung aus Scans, Bild-Fragen (Bildgebung, EKG),
 * Texterkennung (Vision-OCR), Allgemein. Tasks that need images warn when the chosen model cannot read them.
 */
import { useTranslation } from 'react-i18next'
import { Checkbox, Field, Icon, Select } from '@/core/ui'
import { AI_TASKS, type AiProvider, type AiSettings, type AiTask, type AiTaskStatus } from './api'

function Warning({ status, providers }: { status: AiTaskStatus; providers: AiProvider[] }) {
  const { t } = useTranslation('ai')
  if (!status.warning) return null
  const name = (id: string | null | undefined) => providers.find((p) => p.id === id)?.name ?? ''
  const considered = status.providerId ?? null
  const effective = status.effectiveId ? name(status.effectiveId) : ''
  const shown = name(considered) ? t('tasks.quoted', { name: name(considered) }) : t('tasks.defaultProvider')
  const text = t(`tasks.warnings.${status.warning}`, { name: shown })
  const fallback =
    status.warning === 'no_vision' || status.warning === 'vision_failed'
      ? effective && status.effectiveId !== considered
        ? ` ${t('tasks.fallback', { name: effective })}`
        : ` ${t('tasks.off')}`
      : ''
  return (
    <div className="note-strip info ai-task-warning" role="note" data-testid={`task-warning-${status.task}`}>
      <Icon name="alert" />
      <p>
        {text}
        {fallback}
      </p>
    </div>
  )
}

export function TaskAssignment({
  settings,
  providers,
  isAdmin,
  busy,
  onChange,
  onVisionOcr,
}: {
  settings: AiSettings | undefined
  providers: AiProvider[]
  isAdmin: boolean
  busy: boolean
  onChange: (task: AiTask, providerId: string) => void
  onVisionOcr: (value: boolean) => void
}) {
  const { t } = useTranslation('ai')
  const statuses = new Map((settings?.tasks ?? []).map((s) => [s.task, s]))
  const name = (id: string | null | undefined) => providers.find((p) => p.id === id)?.name ?? null
  const enabled = providers.filter((p) => p.enabled)
  return (
    <div className="ai-task-grid">
      {AI_TASKS.map((task) => {
        const status = statuses.get(task)
        const effective = name(settings?.effective?.[task])
        return (
          <div key={task} className="ai-task" data-testid={`task-${task}`}>
            <Field
              label={
                <>
                  {t(`tasks.${task}.label`)}
                  {status?.needsVision && <span className="ai-task-need">{t('tasks.needsVision')}</span>}
                </>
              }
              hint={
                <>
                  {t(`tasks.${task}.hint`)} · {effective ? t('settings.effective', { name: effective }) : t('settings.effectiveNone')}
                </>
              }
            >
              <Select
                value={settings?.taskProviders?.[task] ?? ''}
                disabled={!isAdmin || busy || !settings}
                onChange={(e) => onChange(task, e.target.value)}
                placeholder={t('settings.useDefault')}
                options={enabled.map((p) => ({
                  value: p.id,
                  label: [
                    p.name,
                    p.isLocal ? t('settings.localBadge') : t('settings.cloudBadge'),
                    p.visionEffective ? t('models.vision') : null,
                  ]
                    .filter(Boolean)
                    .join(' · '),
                }))}
              />
            </Field>
            {status && <Warning status={status} providers={providers} />}
            {task === 'ocr' && (
              <Checkbox
                label={t('settings.visionOcr')}
                checked={settings?.visionOcr ?? false}
                disabled={!isAdmin || !settings || busy}
                onChange={(e) => onVisionOcr(e.target.checked)}
              />
            )}
          </div>
        )
      })}
    </div>
  )
}
