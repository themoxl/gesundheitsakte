/**
 * Review component for captures of kind `labs.lab_report` (one row per printed value and date).
 *
 * - raw values stay as printed; edits go into `corrected_*` (the backend re-normalises, raw is never changed)
 * - the code dropdown sets `code` + `code_source: 'user'` -> on apply the raw name becomes an alias
 * - rows are AI-styled (violet dashed) until confirmed; unconfirmed rows are stored unverified
 * - Enter never confirms anything (docs/design.md "Prüf-Warteschlange")
 */
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { Badge, Button, cx, Input, Select } from '@/core/ui'
import { useLabCatalog, type LabItem, type LabReportPayload } from './api'
import { formatValueWithUnit } from './units'
import './labs.css'

type Check = CaptureReviewerProps['checks'][number]

export interface LabReportReviewerProps extends CaptureReviewerProps {
  readOnly?: boolean
  /** Review page: which row has the focus (Thea `field`) */
  onFocusItem?: (index: number, label: string) => void
}

function itemChecks(checks: Check[], index: number): Check[] {
  const prefix = `/items/${index}/`
  return checks.filter((c) => c.item?.startsWith(prefix))
}

/** Items that may be confirmed by "Alle bestätigen": included and without failing checks. */
export function confirmableIndexes(items: LabItem[], checks: Check[]): number[] {
  return items
    .map((item, index) => ({ item, index }))
    .filter(({ item, index }) => item.include !== false && !itemChecks(checks, index).some((c) => c.status === 'fail'))
    .map(({ index }) => index)
}

export function LabReportReviewer({ payload, checks, onChange, readOnly = false, onFocusItem }: LabReportReviewerProps) {
  const { t, i18n } = useTranslation('labs')
  const catalog = useLabCatalog()
  const lang = i18n.language === 'en' ? 'en' : 'de'
  const data = payload as LabReportPayload
  const items: LabItem[] = useMemo(() => (Array.isArray(data.items) ? data.items : []), [data.items])
  const codeOptions = useMemo(
    () =>
      [...(catalog.data?.codes ?? [])]
        .map((c) => ({ value: c.id, label: c.names[lang] ?? c.names.de ?? c.id }))
        .sort((a, b) => a.label.localeCompare(b.label, lang)),
    [catalog.data, lang],
  )
  const confirmable = confirmableIndexes(items, checks)
  const confirmedCount = items.filter((i) => i.include !== false && i.confirmed).length
  const includedCount = items.filter((i) => i.include !== false).length

  const setItem = (index: number, patch: Partial<LabItem>) => {
    const next = items.slice()
    next[index] = { ...items[index], ...patch }
    onChange({ ...data, items: next })
  }
  const confirmAll = () => {
    const wanted = new Set(confirmable)
    onChange({ ...data, items: items.map((item, index) => (wanted.has(index) ? { ...item, confirmed: true } : item)) })
  }
  const corrected = (raw: string | null | undefined, value: string) => (value === (raw ?? '') ? null : value)

  return (
    <div className="stack lab-reviewer">
      <div className="row wrap">
        {data.lab_name && <strong>{data.lab_name}</strong>}
        <span className="tiny muted">{t('review.counts', { confirmed: confirmedCount, total: includedCount })}</span>
        <span className="spacer" />
        {!readOnly && (
          <Button size="small" icon="check" onClick={confirmAll} disabled={confirmable.length === 0}>
            {t('review.confirmAll')}
          </Button>
        )}
      </div>
      <p className="tiny muted">{t('review.hint')}</p>
      <div className="table-wrap">
        <table className="table dense lab-review-table">
          <caption className="sr-only">{t('review.caption')}</caption>
          <thead>
            <tr>
              <th scope="col">{t('review.include')}</th>
              <th scope="col">{t('review.confirmed')}</th>
              <th scope="col">{t('review.printedName')}</th>
              <th scope="col">{t('review.code')}</th>
              <th scope="col">{t('review.value')}</th>
              <th scope="col">{t('review.unit')}</th>
              <th scope="col">{t('review.reference')}</th>
              <th scope="col">{t('review.date')}</th>
              <th scope="col">{t('review.checks')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item, index) => {
              const own = itemChecks(checks, index)
              const problems = own.filter((c) => c.status !== 'ok')
              const included = item.include !== false
              const label = item.raw_name
              const focus = () => onFocusItem?.(index, label)
              return (
                <tr
                  key={index}
                  className={cx(!included && 'lab-excluded', included && !item.confirmed && 'lab-ki', included && item.confirmed && 'lab-confirmed')}
                  onFocus={focus}
                >
                  <td>
                    <input
                      type="checkbox"
                      aria-label={t('review.includeRow', { name: label })}
                      checked={included}
                      disabled={readOnly}
                      onChange={(e) => setItem(index, { include: e.target.checked })}
                    />
                  </td>
                  <td>
                    <input
                      type="checkbox"
                      aria-label={t('review.confirmRow', { name: label })}
                      checked={Boolean(item.confirmed)}
                      disabled={readOnly || !included}
                      onChange={(e) => setItem(index, { confirmed: e.target.checked })}
                    />
                  </td>
                  <td>
                    <span className="lab-raw-name">{item.raw_name}</span>
                    {item.page_no ? <small className="muted"> · {t('source.page', { page: item.page_no })}</small> : null}
                  </td>
                  <td>
                    <Select
                      aria-label={t('review.codeRow', { name: label })}
                      value={item.code ?? ''}
                      disabled={readOnly}
                      placeholder={t('review.unmapped')}
                      options={codeOptions.length ? codeOptions : item.code ? [{ value: item.code, label: item.code }] : []}
                      onChange={(e) => setItem(index, { code: e.target.value || null, code_source: e.target.value ? 'user' : null })}
                    />
                  </td>
                  <td>
                    <Input
                      aria-label={t('review.valueRow', { name: label })}
                      value={item.corrected_value ?? item.raw_value ?? ''}
                      readOnly={readOnly}
                      onChange={(e) => setItem(index, { corrected_value: corrected(item.raw_value, e.target.value) })}
                    />
                    {item.value_ok && !item.no_result && (
                      <small className="muted lab-normalized">
                        → {formatValueWithUnit({ valueNum: item.value_num ?? null, comparator: item.comparator, valueText: item.value_text, unit: item.unit })}
                      </small>
                    )}
                  </td>
                  <td>
                    <Input
                      aria-label={t('review.unitRow', { name: label })}
                      value={item.corrected_unit ?? item.raw_unit ?? ''}
                      readOnly={readOnly}
                      onChange={(e) => setItem(index, { corrected_unit: corrected(item.raw_unit, e.target.value) })}
                    />
                  </td>
                  <td>
                    <Input
                      aria-label={t('review.referenceRow', { name: label })}
                      value={item.corrected_reference ?? item.raw_reference ?? ''}
                      readOnly={readOnly}
                      onChange={(e) => setItem(index, { corrected_reference: corrected(item.raw_reference, e.target.value) })}
                    />
                  </td>
                  <td>
                    <input
                      type="date"
                      className="input"
                      aria-label={t('review.dateRow', { name: label })}
                      value={item.collected_on ?? ''}
                      readOnly={readOnly}
                      onChange={(e) => setItem(index, { collected_on: e.target.value || null })}
                    />
                    {item.raw_date && <small className="muted"> {item.raw_date}</small>}
                  </td>
                  <td>
                    <div className="lab-checks">
                      {problems.length === 0 && own.length > 0 && <Badge tone="ok">{t('review.checksOk')}</Badge>}
                      {problems.map((c) => (
                        <Badge key={`${c.rule}-${c.item}`} tone={c.status === 'fail' ? 'info' : 'warn'} title={c.rule}>
                          {c.message}
                        </Badge>
                      ))}
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default LabReportReviewer
