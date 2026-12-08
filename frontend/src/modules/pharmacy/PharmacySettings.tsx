/**
 * Einstellungen › Hausapotheke (global, `GET/PUT /api/v1/pharmacy/settings`): who receives the expiry reminders
 * for household packages, and the lead time for "Rezept holen bis". Saving is admin-only; members see the values
 * read-only with a hint.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useAuth } from '@/core/auth/AuthProvider'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Button, EmptyState, Field, Input, LoadingLine, Select, useToast } from '@/core/ui'
import { getSettings, invalidateAfterChange, pharmacyKeys, putSettings, type PharmacySettings as Settings } from './api'
import { pharmacyError } from './shared'
import './pharmacy.css'

export function PharmacySettings() {
  const { t } = useTranslation('pharmacy')
  const settings = useQuery({ queryKey: pharmacyKeys.settings, queryFn: getSettings })
  if (settings.isPending) return <LoadingLine label={t('common:state.loading')} />
  if (settings.error) return <EmptyState compact error icon="alert" title={pharmacyError(settings.error, t)} />
  return <SettingsForm key={JSON.stringify(settings.data)} settings={settings.data} />
}

function SettingsForm({ settings }: { settings: Settings }) {
  const { t } = useTranslation('pharmacy')
  const { isAdmin } = useAuth()
  const { persons } = useActivePerson()
  const queryClient = useQueryClient()
  const toast = useToast()
  const [personId, setPersonId] = useState(settings.householdPersonId ?? '')
  const [leadDays, setLeadDays] = useState(String(settings.reorderLeadDays ?? 7))
  const [invalid, setInvalid] = useState(false)

  const save = useMutation({
    mutationFn: (days: number) => putSettings({ householdPersonId: personId || null, reorderLeadDays: days }),
    onSuccess: async (saved) => {
      queryClient.setQueryData(pharmacyKeys.settings, saved)
      await invalidateAfterChange(queryClient)
      toast(t('settings.saved'))
    },
    onError: (error) => toast(pharmacyError(error, t), { tone: 'error' }),
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const days = Number(leadDays)
    if (!Number.isInteger(days) || days < 0 || days > 60) {
      setInvalid(true)
      return
    }
    setInvalid(false)
    save.mutate(days)
  }

  const options = persons.map((p) => ({ value: p.id, label: p.displayName }))
  if (settings.householdPersonId && !options.some((o) => o.value === settings.householdPersonId)) {
    options.push({ value: settings.householdPersonId, label: t('owner.unknownPerson') })
  }

  return (
    <section className="settings-section pha-settings">
      <h3>{t('settings.title')}</h3>
      <form className="stack" onSubmit={submit} aria-label={t('settings.title')} noValidate>
        {!isAdmin && (
          <div className="note-strip info" role="note">
            <p>{t('settings.adminOnly')}</p>
          </div>
        )}
        <fieldset className="plain-fieldset stack" disabled={!isAdmin}>
          <Field label={t('settings.householdPerson')} hint={t('settings.householdPersonHint')}>
            <Select
              value={personId}
              onChange={(e) => setPersonId(e.target.value)}
              options={options}
              placeholder={t('settings.householdPersonNone')}
            />
          </Field>
          <Field label={t('settings.leadDays')} hint={t('settings.leadDaysHint')} error={invalid ? t('settings.leadDaysInvalid') : undefined}>
            <Input
              type="number"
              min={0}
              max={60}
              step={1}
              inputMode="numeric"
              value={leadDays}
              onChange={(e) => setLeadDays(e.target.value)}
              className="pha-input-short"
            />
          </Field>
          <div>
            <Button type="submit" variant="primary" busy={save.isPending}>
              {t('common:actions.save')}
            </Button>
          </div>
        </fieldset>
      </form>
    </section>
  )
}
