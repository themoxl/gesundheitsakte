/**
 * Integrations (settings panel and /vitals/integrations): ingest endpoints, token hint, copy-paste example
 * configurations (Home Assistant rest_command, Health Auto Export, Health Connect, generic JSON) and the
 * Home Assistant entity mapping (admins). Withings/Garmin: CSV export + table import.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { useAuth } from '@/core/auth/AuthProvider'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { Button, Checkbox, EmptyState, Field, IconButton, Input, Select, Table, useToast } from '@/core/ui'
import {
  createHaMapping,
  deleteHaMapping,
  listHaMappings,
  listTypes,
  updateHaMapping,
  vitalsError,
  vitalsKeys,
  type HaMapping,
} from './api'
import './vitals.css'

const origin = () => (typeof location === 'undefined' ? 'https://akte.example' : location.origin)

export const haRestCommand = (base: string) => `# configuration.yaml
rest_command:
  gesundheitsakte_vital:
    url: "${base}/api/v1/ingest/home-assistant"
    method: POST
    headers:
      Authorization: "Bearer ga_DEIN_TOKEN"
    content_type: "application/json; charset=utf-8"
    payload: >-
      {"entity_id": "{{ entity_id }}",
       "state": "{{ states(entity_id) }}",
       "unit": "{{ state_attr(entity_id, 'unit_of_measurement') }}",
       "last_changed": "{{ states[entity_id].last_changed.isoformat() }}",
       "attributes": {{ states[entity_id].attributes | to_json }}}`

export const haAutomation = `# automations.yaml
- alias: "Vitalwerte an die Gesundheitsakte"
  mode: queued
  trigger:
    - platform: state
      entity_id:
        - sensor.blutdruck_systolisch
        - sensor.blutdruck_diastolisch
        - sensor.blutdruck_puls
  condition:
    - "{{ trigger.to_state.state not in ['unknown', 'unavailable'] }}"
  action:
    - service: rest_command.gesundheitsakte_vital
      data:
        entity_id: "{{ trigger.entity_id }}"`

const healthConnectExample = `{
  "records": [
    {"type": "BloodPressure", "time": "2026-12-03T07:30:00+01:00",
     "systolic": {"inMillimetersOfMercury": 120}, "diastolic": {"inMillimetersOfMercury": 80},
     "metadata": {"id": "uuid-from-health-connect", "dataOrigin": "com.example.app"}},
    {"type": "HeartRate", "samples": [{"time": "2026-12-03T07:31:00+01:00", "beatsPerMinute": 64}]},
    {"type": "Weight", "time": "2026-12-03T07:00:00+01:00", "weight": {"inKilograms": 72.4}},
    {"type": "BodyTemperature", "time": "2026-12-03T08:00:00+01:00", "temperature": {"inCelsius": 36.8}},
    {"type": "OxygenSaturation", "time": "2026-12-03T08:00:00+01:00", "percentage": {"value": 97}}
  ]
}`

const genericExample = (base: string) => `curl -X POST "${base}/api/v1/ingest/generic" \\
  -H "Authorization: Bearer ga_DEIN_TOKEN" \\
  -H "Content-Type: application/json" \\
  -d '[{"type": "bp", "time": "2026-12-03T07:30:00+01:00", "systolic": 120, "diastolic": 80, "pulse": 64, "id": "skript-1"},
       {"type": "weight", "time": "2026-12-03T07:00:00+01:00", "value": 72.4, "unit": "kg"}]'`

function CodeBlock({ code, label }: { code: string; label: string }) {
  const { t } = useTranslation('vitals')
  const toast = useToast()
  return (
    <div className="vit-code">
      <IconButton
        icon="document"
        label={t('integrations.copy', { what: label })}
        className="vit-code-copy"
        onClick={() => void navigator.clipboard?.writeText(code).then(() => toast(t('integrations.copied')))}
      />
      <pre className="mono" tabIndex={0} aria-label={label}>
        {code}
      </pre>
    </div>
  )
}

function Section({ title, children, open }: { title: string; children: ReactNode; open?: boolean }) {
  return (
    <details className="vit-section" open={open}>
      <summary>{title}</summary>
      <div className="stack vit-section-body">{children}</div>
    </details>
  )
}

function HaMappings() {
  const { t, i18n } = useTranslation('vitals')
  const queryClient = useQueryClient()
  const { persons } = useActivePerson()
  const mappings = useQuery({ queryKey: vitalsKeys.haMappings(), queryFn: listHaMappings })
  const types = useQuery({ queryKey: vitalsKeys.types(), queryFn: listTypes })
  const lang = i18n.language === 'en' ? 'en' : 'de'
  const codes = Array.from(
    new Map(
      (types.data ?? []).flatMap((type) => type.components.map((c) => [c.code, c.names[lang] ?? c.names.de ?? c.code] as const)),
    ).entries(),
  ).map(([value, label]) => ({ value, label }))
  const [entityId, setEntityId] = useState('')
  const [code, setCode] = useState('')
  const [personId, setPersonId] = useState('')
  const [groupKey, setGroupKey] = useState('')
  const invalidate = () => queryClient.invalidateQueries({ queryKey: vitalsKeys.haMappings() })
  const create = useMutation({
    mutationFn: () =>
      createHaMapping({ entityId: entityId.trim(), code, personId: personId || null, groupKey: groupKey.trim() || null, unit: null, enabled: true, note: null }),
    onSuccess: async () => {
      setEntityId('')
      setGroupKey('')
      await invalidate()
    },
  })
  const toggle = useMutation({ mutationFn: (m: HaMapping) => updateHaMapping(m.id, { enabled: !m.enabled }), onSuccess: invalidate })
  const remove = useMutation({ mutationFn: (m: HaMapping) => deleteHaMapping(m.id), onSuccess: invalidate })
  const submit = (event: FormEvent) => {
    event.preventDefault()
    create.mutate()
  }
  const personName = (id: string | null) => (id ? (persons.find((p) => p.id === id)?.displayName ?? id) : t('integrations.ha.tokenPerson'))
  return (
    <div className="stack">
      <p className="small">{t('integrations.ha.mappingHint')}</p>
      <Table<HaMapping>
        caption={t('integrations.ha.mappingTitle')}
        rows={mappings.data ?? []}
        rowKey={(m) => m.id}
        dense
        empty={<EmptyState compact icon="link" title={t('integrations.ha.mappingEmpty')} />}
        columns={[
          { key: 'entityId', header: t('integrations.ha.entity'), render: (m) => <span className="mono">{m.entityId}</span> },
          { key: 'code', header: t('integrations.ha.code'), render: (m) => codes.find((c) => c.value === m.code)?.label ?? m.code },
          { key: 'person', header: t('integrations.ha.person'), render: (m) => personName(m.personId) },
          { key: 'group', header: t('integrations.ha.group'), render: (m) => m.groupKey ?? '–' },
          {
            key: 'enabled',
            header: t('integrations.ha.enabled'),
            render: (m) => <Checkbox label={t('integrations.ha.enabled')} className="vit-inline-check" checked={m.enabled} onChange={() => toggle.mutate(m)} />,
          },
          { key: 'actions', header: '', render: (m) => <IconButton icon="trash" label={t('common:actions.delete')} onClick={() => remove.mutate(m)} /> },
        ]}
      />
      <form className="stack vit-ha-form" onSubmit={submit}>
        <div className="field-row">
          <Field label={t('integrations.ha.entity')} hint={t('integrations.ha.entityHint')}>
            <Input value={entityId} onChange={(e) => setEntityId(e.target.value)} placeholder="sensor.blutdruck_systolisch" required />
          </Field>
          <Field label={t('integrations.ha.code')}>
            <Select value={code} onChange={(e) => setCode(e.target.value)} options={codes} placeholder={t('integrations.ha.choose')} required />
          </Field>
        </div>
        <div className="field-row">
          <Field label={t('integrations.ha.person')}>
            <Select
              value={personId}
              onChange={(e) => setPersonId(e.target.value)}
              placeholder={t('integrations.ha.tokenPerson')}
              options={persons.map((p) => ({ value: p.id, label: p.displayName }))}
            />
          </Field>
          <Field label={t('integrations.ha.group')} hint={t('integrations.ha.groupHint')}>
            <Input value={groupKey} onChange={(e) => setGroupKey(e.target.value)} placeholder="blutdruck" />
          </Field>
        </div>
        {(create.error || toggle.error || remove.error) && <p className="field-error">{vitalsError(create.error ?? toggle.error ?? remove.error, t)}</p>}
        <div>
          <Button type="submit" variant="primary" size="small" busy={create.isPending} disabled={!entityId.trim() || !code}>
            {t('integrations.ha.add')}
          </Button>
        </div>
      </form>
    </div>
  )
}

export function IntegrationsPanel() {
  const { t } = useTranslation('vitals')
  const { isAdmin } = useAuth()
  const base = origin()
  const url = (adapter: string) => `${base}/api/v1/ingest/${adapter}`
  return (
    <div className="stack vit-integrations">
      <p className="small">{t('integrations.intro')}</p>
      <div className="note-strip">
        <p className="small">
          {t('integrations.tokenHint')} <Link to="/settings">{t('integrations.tokenLink')}</Link>
        </p>
      </div>
      <Section title={t('integrations.adapters.home-assistant')} open>
        <div className="note-strip info">
          <div className="stack">
            <strong>{t('integrations.ha.nativeTitle')}</strong>
            <p className="small">{t('integrations.ha.nativeHint')}</p>
            <Link className="btn primary" to="/home-assistant">{t('integrations.ha.nativeOpen')}</Link>
          </div>
        </div>
        <h4>{t('integrations.ha.legacyTitle')}</h4>
        <p className="small">{t('integrations.ha.intro')}</p>
        <p className="small">
          {t('integrations.endpoint')}: <span className="mono">{url('home-assistant')}</span>
        </p>
        <CodeBlock code={haRestCommand(base)} label="rest_command" />
        <CodeBlock code={haAutomation} label="automation" />
        <p className="tiny muted">{t('integrations.ha.dedupe')}</p>
        {isAdmin ? <HaMappings /> : <p className="small muted">{t('integrations.ha.adminOnly')}</p>}
      </Section>
      <Section title={t('integrations.adapters.health-auto-export')}>
        <p className="small">{t('integrations.hae.intro')}</p>
        <ol className="small vit-steps">
          <li>{t('integrations.hae.step1')}</li>
          <li>
            {t('integrations.hae.step2')} <span className="mono">{url('health-auto-export')}</span>
          </li>
          <li>
            {t('integrations.hae.step3')} <span className="mono">Authorization: Bearer ga_…</span>
          </li>
          <li>{t('integrations.hae.step4')}</li>
          <li>{t('integrations.hae.step5')}</li>
        </ol>
        <p className="tiny muted">{t('integrations.hae.note')}</p>
      </Section>
      <Section title={t('integrations.adapters.health-connect')}>
        <p className="small">{t('integrations.hc.intro')}</p>
        <p className="small">
          {t('integrations.endpoint')}: <span className="mono">{url('health-connect')}</span>
        </p>
        <CodeBlock code={healthConnectExample} label="Health Connect JSON" />
        <p className="tiny muted">{t('integrations.hc.note')}</p>
      </Section>
      <Section title={t('integrations.adapters.generic')}>
        <p className="small">{t('integrations.generic.intro')}</p>
        <CodeBlock code={genericExample(base)} label="curl" />
      </Section>
      <Section title={t('integrations.appleExport.title')}>
        <p className="small">
          {t('integrations.appleExport.text')} <Link to="/vitals/import">{t('nav.import')}</Link>
        </p>
      </Section>
      <Section title={t('integrations.cloud.title')}>
        <p className="small">{t('integrations.cloud.text')}</p>
      </Section>
    </div>
  )
}
