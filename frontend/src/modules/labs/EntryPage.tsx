/** Manual entry: one collection date, several values. Typed by a human -> verified immediately. */
import { useMutation } from '@tanstack/react-query'
import { useMemo, useState, type FormEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, unwrap } from '@/core/api'
import { todayIso } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, DateInput, EmptyState, Field, IconButton, Input, LoadingLine, PersonBadge, Select, useToast } from '@/core/ui'
import { labErrorMessage, useInvalidateLabs, useLabCatalog, type LabCode } from './api'
import { unitLabel } from './units'
import './labs.css'

interface Row {
  key: number
  code: string
  value: string
  unit: string
  reference: string
}

let nextKey = 1
const emptyRow = (): Row => ({ key: nextKey++, code: '', value: '', unit: '', reference: '' })
const defaultUnit = (code: LabCode | undefined) => (code?.canonicalUnit ? unitLabel(code.canonicalUnit) || '' : '')

export default function EntryPage() {
  const { t, i18n } = useTranslation('labs')
  const navigate = useNavigate()
  const toast = useToast()
  const invalidate = useInvalidateLabs()
  const { person, personId } = useActivePerson()
  const catalog = useLabCatalog()
  const [collectedOn, setCollectedOn] = useState<string | null>(todayIso())
  const [labName, setLabName] = useState('')
  const [filter, setFilter] = useState('')
  const [rows, setRows] = useState<Row[]>(() => [emptyRow(), emptyRow(), emptyRow()])
  const [errorIndex, setErrorIndex] = useState<number | null>(null)
  const lang = i18n.language === 'en' ? 'en' : 'de'
  const codes = useMemo(() => catalog.data?.codes ?? [], [catalog.data])
  const byId = useMemo(() => new Map(codes.map((c) => [c.id, c])), [codes])
  const nameOf = (c: LabCode) => c.names[lang] ?? c.names.de ?? c.id
  const sorted = useMemo(
    () => [...codes].sort((a, b) => (a.names[lang] ?? a.id).localeCompare(b.names[lang] ?? b.id, lang)),
    [codes, lang],
  )

  useTheaContext({ module: 'labs', screen: 'quick-entry', personId, viewText: t('entry.viewText') })

  const filled = rows.filter((r) => r.code && r.value.trim())
  const save = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST('/api/v1/labs/entries', {
          body: {
            personId: personId!,
            collectedOn: collectedOn ?? todayIso(),
            labName: labName.trim() || null,
            items: filled.map((r) => ({
              code: r.code,
              value: r.value.trim(),
              unit: r.unit.trim() || null,
              reference: r.reference.trim() || null,
            })),
          },
        }),
      ),
    onSuccess: async () => {
      await invalidate()
      toast(t('entry.saved', { count: filled.length }))
      navigate('/labs')
    },
    onError: (error) => {
      const index = error instanceof ApiError ? (error.detail.index as number | undefined) : undefined
      setErrorIndex(typeof index === 'number' ? index : null)
    },
  })

  if (!person || !personId) return <EmptyState icon="users" title={t('noPerson')} />
  if (!person.canWrite) return <EmptyState icon="shield" title={t('entry.readOnly')} />

  const update = (key: number, patch: Partial<Row>) =>
    setRows((list) =>
      list.map((row) => {
        if (row.key !== key) return row
        const next = { ...row, ...patch }
        if (patch.code !== undefined && (!row.unit || row.unit === defaultUnit(byId.get(row.code)))) {
          next.unit = defaultUnit(byId.get(patch.code))
        }
        return next
      }),
    )
  const options = (current: string) => {
    const needle = filter.trim().toLowerCase()
    return sorted
      .filter((c) => c.id === current || !needle || nameOf(c).toLowerCase().includes(needle) || c.id.includes(needle))
      .map((c) => ({ value: c.id, label: nameOf(c) }))
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    setErrorIndex(null)
    if (filled.length > 0) save.mutate()
  }
  const failedRow = errorIndex !== null ? filled[errorIndex]?.key : undefined

  return (
    <Page
      title={t('entry.title')}
      breadcrumb={
        <>
          <Link to="/labs">{t('nav.title')}</Link> › <span>{t('entry.title')}</span>
        </>
      }
      actions={<PersonBadge name={person.displayName} color={person.color} />}
    >
      {catalog.isPending && <LoadingLine label={t('common:state.loading')} />}
      <form className="lab-entry stack" onSubmit={submit}>
        <div className="field-row3">
          <Field label={t('entry.date')}>
            <DateInput value={collectedOn} onValueChange={setCollectedOn} required max={todayIso()} />
          </Field>
          <Field label={t('entry.lab')}>
            <Input value={labName} onChange={(e) => setLabName(e.target.value)} maxLength={200} />
          </Field>
          <Field label={t('entry.filter')} hint={t('entry.filterHint')}>
            <Input value={filter} onChange={(e) => setFilter(e.target.value)} type="search" />
          </Field>
        </div>
        <div className="table-wrap">
          <table className="table dense lab-entry-table">
            <caption className="sr-only">{t('entry.title')}</caption>
            <thead>
              <tr>
                <th scope="col">{t('entry.parameter')}</th>
                <th scope="col">{t('entry.value')}</th>
                <th scope="col">{t('entry.unit')}</th>
                <th scope="col">{t('entry.reference')}</th>
                <th scope="col">
                  <span className="sr-only">{t('entry.remove')}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row, index) => (
                <tr key={row.key} className={failedRow === row.key ? 'lab-row-error' : undefined}>
                  <td>
                    <Select
                      aria-label={t('entry.parameterRow', { n: index + 1 })}
                      value={row.code}
                      onChange={(e) => update(row.key, { code: e.target.value })}
                      options={options(row.code)}
                      placeholder={t('entry.choose')}
                    />
                  </td>
                  <td>
                    <Input
                      aria-label={t('entry.valueRow', { n: index + 1 })}
                      value={row.value}
                      onChange={(e) => update(row.key, { value: e.target.value })}
                      placeholder={t('entry.valuePlaceholder')}
                      inputMode="text"
                      maxLength={100}
                    />
                  </td>
                  <td>
                    <Input
                      aria-label={t('entry.unitRow', { n: index + 1 })}
                      value={row.unit}
                      onChange={(e) => update(row.key, { unit: e.target.value })}
                      maxLength={64}
                    />
                  </td>
                  <td>
                    <Input
                      aria-label={t('entry.referenceRow', { n: index + 1 })}
                      value={row.reference}
                      onChange={(e) => update(row.key, { reference: e.target.value })}
                      placeholder={t('entry.referencePlaceholder')}
                      maxLength={120}
                    />
                  </td>
                  <td>
                    <IconButton
                      icon="x"
                      label={t('entry.remove')}
                      onClick={() => setRows((list) => (list.length > 1 ? list.filter((r) => r.key !== row.key) : [emptyRow()]))}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="row wrap">
          <Button icon="plus" onClick={() => setRows((list) => [...list, emptyRow()])}>
            {t('entry.addRow')}
          </Button>
          <span className="spacer" />
          <span className="tiny muted">{t('entry.verifiedHint')}</span>
          <Button type="submit" variant="primary" busy={save.isPending} disabled={filled.length === 0}>
            {t('entry.save', { count: filled.length })}
          </Button>
        </div>
        {save.error && (
          <p className="field-error" role="alert">
            {labErrorMessage(save.error, t)}
          </p>
        )}
      </form>
    </Page>
  )
}
