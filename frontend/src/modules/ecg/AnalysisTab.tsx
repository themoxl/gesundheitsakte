/**
 * "Analyse": signal analysis per trace and lead - "automatisch berechnet (Signalanalyse) – keine Diagnose" - next to
 * the printed values "laut Befund". Beats, heart rate (mean/min/max from RR), RR mean, SDNN, RMSSD, signal quality and
 * usable signal, plus the RR tachogram. No rhythm or disease labels, no QTc, no thresholds or ratings.
 */
import { useQuery } from '@tanstack/react-query'
import type { EChartsOption } from 'echarts'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { EChart, useChartTheme } from '@/core/charts'
import { formatNumber } from '@/core/format'
import { Badge, EmptyState, LoadingLine, Select } from '@/core/ui'
import type { EcgExam } from './api'
import { getAnalysis, studioKeys, type Trace } from './studio'
import { sourceTone } from './TracesTab'

const value = (v: number | null | undefined, unit: string, digits?: number) => (v === null || v === undefined ? '—' : `${formatNumber(v, digits)} ${unit}`.trim())

export function AnalysisTab({ exam, traces, selectedId, onSelectTrace }: { exam: EcgExam; traces: Trace[]; selectedId: string | null; onSelectTrace: (id: string) => void }) {
  const { t } = useTranslation('ecg')
  const theme = useChartTheme()
  const trace = traces.find((tr) => tr.id === selectedId) ?? traces[0] ?? null
  const [lead, setLead] = useState('')
  const query = useQuery({ queryKey: studioKeys.analysis(trace?.id ?? ''), queryFn: () => getAnalysis(trace!.id), enabled: !!trace })
  const result = query.data
  const current = result?.leads.find((l) => l.lead === lead) ?? result?.leads.find((l) => l.lead === result.primary) ?? result?.leads[0] ?? null
  const option = useMemo<EChartsOption>(() => {
    const points = (current?.rrAtMs ?? []).map((at, i) => [at / 1000, current?.rrMs[i] ?? null])
    return {
      animation: false,
      grid: { left: 56, right: 18, top: 24, bottom: 40 },
      xAxis: { type: 'value', name: 's', nameLocation: 'middle', nameGap: 26, min: 'dataMin', max: 'dataMax', axisLabel: { color: theme.axis }, splitLine: { show: false } },
      yAxis: { type: 'value', name: 'RR (ms)', scale: true, axisLabel: { color: theme.axis }, splitLine: { show: true, lineStyle: { color: theme.grid } } },
      tooltip: { trigger: 'axis', renderMode: 'richText' },
      series: [{ type: 'line', name: 'RR', data: points, smooth: false, showSymbol: true, symbolSize: 5, lineStyle: { color: theme.series[0], width: 1.5 }, itemStyle: { color: theme.series[0] } }],
    }
  }, [current, theme])
  if (!trace) return <EmptyState compact icon="activity" title={t('analysis.empty')} text={t('analysis.emptyHint')} />
  const rows: Array<{ key: string; reported: string; computed: string }> = current
    ? [
        { key: 'beats', reported: '—', computed: formatNumber(current.beats) },
        { key: 'hrMean', reported: value(exam.heartRateBpm, '/min'), computed: value(current.hrMean, '/min') },
        { key: 'hrMin', reported: '—', computed: value(current.hrMin, '/min') },
        { key: 'hrMax', reported: '—', computed: value(current.hrMax, '/min') },
        { key: 'rrMean', reported: '—', computed: value(current.rrMeanMs, 'ms') },
        { key: 'sdnn', reported: '—', computed: value(current.sdnnMs, 'ms') },
        { key: 'rmssd', reported: '—', computed: value(current.rmssdMs, 'ms') },
        { key: 'sqi', reported: '—', computed: current.sqi === null || current.sqi === undefined ? '—' : formatNumber(current.sqi, 2) },
        { key: 'coverage', reported: '—', computed: `${formatNumber(Math.round(current.coverage * 100))} %` },
        { key: 'duration', reported: value(exam.durationMinutes, 'min'), computed: value(current.durationMs / 1000, 's', 1) },
      ]
    : []
  return (
    <div className="stack ecg-analysis">
      <div className="toolbar ecg-toolbar">
        <Select aria-label={t('analysis.trace')} value={trace.id} onChange={(e) => { onSelectTrace(e.target.value); setLead('') }} options={traces.map((tr) => ({ value: tr.id, label: `${tr.label} · ${t(`source.${tr.source}`)}` }))} />
        {result && result.leads.length > 1 ? (
          <Select aria-label={t('trace.lead')} value={current?.lead ?? ''} onChange={(e) => setLead(e.target.value)} options={result.leads.map((l) => ({ value: l.lead, label: `${t('trace.lead')} ${l.lead}` }))} />
        ) : null}
        <Badge tone={sourceTone(trace.source)}>{t(`source.${trace.source}`)}</Badge>
      </div>
      <div className="note-strip info">
        <p>{t('analysis.disclaimer')}</p>
      </div>
      {trace.reconstructed ? <p className="muted small">{t('analysis.reconstructedHint')}</p> : null}
      {query.isPending ? <LoadingLine label={t('common:state.loading')} /> : null}
      {query.isError ? <p className="field-error">{errorMessage(query.error, t, 'ecg')}</p> : null}
      {current ? (
        <>
          <div className="table-wrap">
            <table className="table dense ecg-analysis-table">
              <caption className="sr-only">{t('analysis.title')}</caption>
              <thead>
                <tr>
                  <th scope="col">{t('analysis.value')}</th>
                  <th scope="col" className="num">
                    {t('analysis.reported')}
                  </th>
                  <th scope="col" className="num">
                    {t('analysis.computed')}
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.key}>
                    <th scope="row">
                      {t(`analysis.rows.${row.key}`)}
                      <small className="muted ecg-row-kind">{t(`analysis.help.${row.key}`)}</small>
                    </th>
                    <td className="num">{row.reported}</td>
                    <td className="num">{row.computed}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {current.beats === 0 ? <p className="muted small">{t('analysis.noBeats')}</p> : null}
          {current.rrMs.length > 1 ? (
            <section className="stack">
              <h4 className="eyebrow">{t('analysis.tachogram')}</h4>
              <EChart option={option} height={240} ariaLabel={t('analysis.tachogram')} />
            </section>
          ) : null}
          <p className="muted tiny">{t('analysis.method', { version: current.version })}</p>
        </>
      ) : null}
    </div>
  )
}
