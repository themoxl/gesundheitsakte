/** Settings tab "Labor": preferred unit system (conventional mg/dl vs SI mmol/l), stored per user. */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { api, unwrap } from '@/core/api'
import { useToast } from '@/core/ui'
import { labKeys, type UnitSystem } from './api'
import { Seg } from './components/bits'

export const UNIT_SYSTEM_SETTING = 'labs.unit_system'

export function LabSettings() {
  const { t } = useTranslation('labs')
  const toast = useToast()
  const queryClient = useQueryClient()
  const settings = useQuery({ queryKey: ['settings'], queryFn: () => unwrap(api.GET('/api/v1/settings')) })
  const stored = settings.data?.values[UNIT_SYSTEM_SETTING]
  const value: UnitSystem = stored === 'si' ? 'si' : 'conventional'
  const save = useMutation({
    mutationFn: (system: UnitSystem) => unwrap(api.PUT('/api/v1/settings/user', { body: { values: { [UNIT_SYSTEM_SETTING]: system } } })),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['settings'] })
      await queryClient.invalidateQueries({ queryKey: labKeys.all })
      toast(t('common:state.saved'))
    },
  })
  return (
    <section className="settings-section stack">
      <h3>{t('settings.unitSystem')}</h3>
      <p className="small muted">{t('settings.unitSystemHint')}</p>
      <Seg<UnitSystem>
        label={t('settings.unitSystem')}
        value={value}
        onChange={(v) => save.mutate(v)}
        options={[
          { value: 'conventional', label: t('units.conventionalLong') },
          { value: 'si', label: t('units.siLong') },
        ]}
      />
    </section>
  )
}
