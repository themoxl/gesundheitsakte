/**
 * Printable plan in a BMP-like layout (Wirkstoff · Handelsname · Stärke · Form · Mo Mi Ab zN · Einheit ·
 * Hinweise · Grund). It is an overview from the record, not an official BMP (no barcode) - says so on paper.
 */
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate, formatDateTime } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, EmptyState, Icon, LoadingLine } from '@/core/ui'
import { getPlan, medicationKeys, type PlanRow } from './api'
import { hasRecordedDose } from './parts'
import './medications.css'

function Cell({ value }: { value: string | null }) {
  return <td className="num med-plan-dose" data-dose={hasRecordedDose(value) || undefined}>{value ?? ''}</td>
}

function Row({ row }: { row: PlanRow }) {
  const { t } = useTranslation('medications')
  const structured = row.dosageText === null
  return (
    <tr>
      <td>{row.ingredients ?? ''}</td>
      <td>
        <strong>{row.name}</strong>
      </td>
      <td>{row.strength ?? ''}</td>
      <td>{row.form ?? ''}</td>
      {structured ? (
        <>
          <Cell value={row.morning} />
          <Cell value={row.midday} />
          <Cell value={row.evening} />
          <Cell value={row.night} />
        </>
      ) : (
        <td colSpan={4} className="med-plan-text">
          {row.dosageText}
        </td>
      )}
      <td>
        {row.unit ?? ''}
        {row.weekday ? <span className="muted tiny"> ({t(`weekdays.${row.weekday}`)})</span> : null}
      </td>
      <td>{row.instructions ?? ''}</td>
      <td>{row.reason ?? ''}</td>
    </tr>
  )
}

export default function PlanPage() {
  const { t } = useTranslation('medications')
  const { person } = useActivePerson()
  const personId = person?.id ?? null
  const plan = useQuery({ queryKey: medicationKeys.plan(personId ?? ''), queryFn: () => getPlan(personId!), enabled: !!personId })
  useTheaContext({ module: 'medications', screen: 'plan', personId, viewText: `${t('nav.title')} › ${t('plan.title')}` })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />
  return (
    <Page
      title={t('plan.title')}
      breadcrumb={<Link to="/medications">{t('nav.title')}</Link>}
      actions={
        <Button variant="primary" icon="download" onClick={() => window.print()}>
          {t('actions.print')}
        </Button>
      }
    >
      {plan.isPending ? (
        <LoadingLine label={t('common:state.loading')} />
      ) : plan.isError ? (
        <EmptyState icon="pill" title={t('plan.loadError')} action={<Button onClick={() => void plan.refetch()}>{t('plan.retry')}</Button>} />
      ) : plan.data ? (
        <article className="med-plan" aria-label={t('plan.title')}>
          <header className="med-plan-head">
            <div>
              <h2>
                {t('plan.title')} {t('plan.for')} {plan.data.person.displayName}
              </h2>
              {plan.data.person.birthDate && (
                <p className="small">
                  {t('plan.born')} {formatDate(plan.data.person.birthDate)}
                </p>
              )}
            </div>
            <div className="small med-plan-meta">
              <p>
                {t('plan.printed')} {formatDateTime(plan.data.generatedAt)}
              </p>
              {plan.data.lastChangedAt && (
                <p>
                  {t('plan.changed')} {formatDate(plan.data.lastChangedAt)}
                </p>
              )}
            </div>
          </header>
          {plan.data.sections.length === 0 ? (
            <EmptyState compact icon="pill" title={t('plan.empty')} />
          ) : (
            <div className="table-wrap">
              <table className="table dense med-plan-table">
                <thead>
                  <tr>
                    <th scope="col">{t('plan.ingredient')}</th>
                    <th scope="col">{t('plan.tradeName')}</th>
                    <th scope="col">{t('plan.strength')}</th>
                    <th scope="col">{t('plan.form')}</th>
                    <th scope="col" className="num" title={t('fields.morning')}>
                      <span className="med-plan-full">{t('fields.morning')}</span><span className="med-plan-abbr">{t('plan.mo')}</span>
                    </th>
                    <th scope="col" className="num" title={t('fields.midday')}>
                      <span className="med-plan-full">{t('fields.midday')}</span><span className="med-plan-abbr">{t('plan.mi')}</span>
                    </th>
                    <th scope="col" className="num" title={t('fields.evening')}>
                      <span className="med-plan-full">{t('fields.evening')}</span><span className="med-plan-abbr">{t('plan.ab')}</span>
                    </th>
                    <th scope="col" className="num" title={t('fields.night')}>
                      <span className="med-plan-full">{t('fields.night')}</span><span className="med-plan-abbr">{t('plan.zn')}</span>
                    </th>
                    <th scope="col">{t('plan.unit')}</th>
                    <th scope="col">{t('plan.hints')}</th>
                    <th scope="col">{t('plan.reason')}</th>
                  </tr>
                </thead>
                {plan.data.sections.map((section) => (
                  <tbody key={section.key}>
                    <tr className="med-plan-section">
                      <th colSpan={11} scope="colgroup">
                        {t(`plan.sections.${section.key}`, { defaultValue: section.title })}
                      </th>
                    </tr>
                    {section.rows.map((row) => (
                      <Row key={row.medicationId} row={row} />
                    ))}
                  </tbody>
                ))}
              </table>
            </div>
          )}
          <footer className="med-plan-foot">
            <Icon name="info" /> <span className="small">{t('plan.disclaimer')}</span>
          </footer>
        </article>
      ) : null}
    </Page>
  )
}
