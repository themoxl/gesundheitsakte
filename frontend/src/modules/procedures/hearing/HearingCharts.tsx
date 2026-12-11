import type { EChartsOption } from 'echarts'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { EChart, useChartTheme, type ChartTheme } from '@/core/charts'
import { uiLocale } from '@/core/i18n'
import type { CaloricRun, CaloricSummary, Conduction, Ear, HearingMeasurements, SpontaneousNystagmus } from './types'
import { CALORIC_RUNS, COMPARISON_ROWS, comparisonOf, directionText, TEOAE_METRICS, teoaeValue } from './values'
import './hearing-charts.css'

type AudiogramPoint = HearingMeasurements['audiogram'][number]
const ears = ['right', 'left'] as const
const conductions = ['air', 'bone'] as const
const octave = (frequencyHz: number) => Math.log2(frequencyHz / 125)
const pointKey = (ear: Ear, conduction: Conduction, frequencyHz: number) => `${ear}:${conduction}:${frequencyHz}`
const numberText = (value: number | null | undefined) => value === null || value === undefined
  ? '—'
  : value.toLocaleString(uiLocale(), { maximumFractionDigits: 20, useGrouping: false })

function earColor(ear: Ear, theme: ChartTheme) {
  return theme.series[ear === 'right' ? 0 : 1]
}

interface AudiogramModel {
  frequencies: number[]
  points: Map<string, AudiogramPoint>
  frequencyMin: number
  frequencyMax: number
  thresholdMin: number
  thresholdMax: number
}

function buildAudiogram(points: AudiogramPoint[]): AudiogramModel {
  const frequencies = [...new Set(points.map((point) => point.frequencyHz))].sort((a, b) => a - b)
  const thresholds = points.map((point) => point.dbHl)
  return {
    frequencies,
    points: new Map(points.map((point) => [pointKey(point.ear, point.conduction, point.frequencyHz), point])),
    frequencyMin: Math.floor(octave(Math.min(125, ...frequencies))),
    frequencyMax: Math.ceil(octave(Math.max(8000, ...frequencies))),
    thresholdMin: Math.min(-10, Math.floor(Math.min(...thresholds) / 10) * 10),
    thresholdMax: Math.max(30, Math.ceil(Math.max(...thresholds) / 10) * 10),
  }
}

function chartFont(theme: ChartTheme) {
  return { fontFamily: theme.font, color: theme.axis }
}

function tooltip(theme: ChartTheme) {
  return {
    trigger: 'item' as const,
    renderMode: 'richText' as const,
    backgroundColor: theme.tooltipBg,
    borderColor: theme.grid,
    textStyle: { color: theme.tooltipFg, fontFamily: theme.font },
    confine: true,
  }
}

function EarAudiogram({ ear, model, fullRange }: { ear: Ear; model: AudiogramModel; fullRange: boolean }) {
  const { t } = useTranslation('procedures')
  const theme = useChartTheme()
  const [picked, setPicked] = useState<number>()
  const name = t(`hearing.ear.${ear}`)
  const color = earColor(ear, theme)
  const valuesAt = useCallback((frequency: number) => conductions.flatMap((conduction) => {
    const point = model.points.get(pointKey(ear, conduction, frequency))
    return point ? [`${t(`hearing.conduction.${conduction}`)} ${numberText(point.dbHl)} dB HL`] : []
  }), [model, ear, t])

  const option = useMemo<EChartsOption>(() => ({
    textStyle: chartFont(theme),
    color: [color],
    animation: false,
    grid: { top: 20, bottom: 56, left: 52, right: 20 },
    // Plot octave offsets from 125 Hz so the scale and its ticks match the printed frequencies.
    xAxis: {
      type: 'value', min: model.frequencyMin, max: model.frequencyMax, interval: 1,
      name: t('hearing.charts.frequency'), nameLocation: 'middle', nameGap: 32,
      axisLabel: { formatter: (position: number) => numberText(125 * (2 ** position)) },
      axisLine: { onZero: false },
      splitLine: { show: true, lineStyle: { color: theme.grid } },
    },
    yAxis: {
      type: 'value', inverse: true, min: model.thresholdMin,
      max: fullRange ? Math.max(120, model.thresholdMax) : model.thresholdMax, interval: fullRange ? 20 : 10,
      name: t('hearing.charts.threshold'), nameLocation: 'middle', nameGap: 36,
      axisLine: { onZero: false },
      splitLine: { lineStyle: { color: theme.grid } },
    },
    tooltip: { ...tooltip(theme), formatter: (event: unknown) => {
      const { data } = event as { data?: { frequency?: number } }
      if (data?.frequency === undefined) return ''
      return [`${numberText(data.frequency)} Hz`, ...valuesAt(data.frequency)].join('\n')
    } },
    series: conductions.map((conduction) => ({
      id: conduction,
      name: t(`hearing.conduction.${conduction}`),
      type: 'line',
      smooth: false,
      clip: false,
      connectNulls: false,
      showAllSymbol: true,
      symbol: conduction === 'air' ? 'emptyCircle' : 'emptyRect',
      symbolSize: 8,
      lineStyle: { type: conduction === 'air' ? 'solid' : 'dashed', width: 2, color },
      itemStyle: { color },
      data: model.frequencies.map((frequencyHz) => {
        const record = model.points.get(pointKey(ear, conduction, frequencyHz))
        return { value: [octave(frequencyHz), record?.dbHl ?? null], frequency: frequencyHz }
      }),
    })),
  }), [theme, color, ear, model, fullRange, t, valuesAt])

  const hasData = [...model.points.values()].some((record) => record.ear === ear)
  const pickedValues = picked === undefined ? [] : valuesAt(picked)
  return (
    <div className="proc-hearing-ear">
      <h4 style={{ color }}>{name}</h4>
      {hasData ? <>
        <EChart option={option} height={260} ariaLabel={t('hearing.charts.chartEar', { ear: name })} onEvents={{
          click: (event) => {
            const { data } = event as { data?: { frequency?: number } }
            if (data?.frequency !== undefined) setPicked(data.frequency)
          },
        }} />
        <output className="proc-hearing-point">{pickedValues.length > 0
          && [`${numberText(picked)} Hz`, ...pickedValues].join(' · ')}</output>
      </> : <p className="small muted">{t('hearing.charts.noAudiogramEar')}</p>}
    </div>
  )
}

function Audiogram({ points }: { points: AudiogramPoint[] }) {
  const { t } = useTranslation('procedures')
  const [fullRange, setFullRange] = useState(false)
  const model = useMemo(() => buildAudiogram(points), [points])
  return (
    <section className="proc-hearing-chart" aria-label={t('hearing.charts.audiogram')}>
      <div className="proc-hearing-chart-heading row wrap">
        <h3>{t('hearing.charts.audiogram')}</h3>
        <button type="button" className="btn small" aria-pressed={fullRange} onClick={() => setFullRange(!fullRange)}>
          {t('hearing.charts.fullRange')}
        </button>
      </div>
      <div className="proc-hearing-legend small">
        {conductions.map((conduction) => <span key={conduction}>
          <span className={`proc-hearing-swatch proc-hearing-swatch-${conduction}`} aria-hidden="true" />
          {t(`hearing.conduction.${conduction}`)}
        </span>)}
      </div>
      <div className="proc-hearing-ear-grid">
        {ears.map((ear) => <EarAudiogram key={ear} ear={ear} model={model} fullRange={fullRange} />)}
      </div>
      <details className="proc-hearing-values">
        <summary>{t('hearing.charts.values')}</summary>
        <div className="proc-hearing-table-wrap">
          <table className="table proc-hearing-table" aria-label={t('hearing.charts.audiogram')}>
            <thead>
              <tr>
                <th scope="col" rowSpan={2}>{t('hearing.charts.frequency')}</th>
                {ears.map((ear) => <th scope="colgroup" colSpan={2} key={ear}>{t(`hearing.ear.${ear}`)}</th>)}
              </tr>
              <tr>{ears.flatMap((ear) => conductions.map((conduction) =>
                <th scope="col" key={`${ear}:${conduction}`}>{t(`hearing.conduction.${conduction}`)} ({t('hearing.charts.threshold')})</th>,
              ))}</tr>
            </thead>
            <tbody>{model.frequencies.map((frequency) => <tr key={frequency}>
              <th scope="row">{numberText(frequency)}</th>
              {ears.flatMap((ear) => conductions.map((conduction) =>
                <td key={`${ear}:${conduction}`}>{numberText(model.points.get(pointKey(ear, conduction, frequency))?.dbHl)}</td>,
              ))}
            </tr>)}</tbody>
          </table>
        </div>
      </details>
    </section>
  )
}

function Teoae({ records }: { records: HearingMeasurements['teoae'] }) {
  const { t } = useTranslation('procedures')
  const byEar = new Map(records.map((record) => [record.ear, record]))
  // Reproducibility and SNR as always; stability and peak only where the printout had them.
  const metrics = TEOAE_METRICS.filter((metric) => metric === 'reproducibility' || metric === 'snr' || records.some((record) => teoaeValue(record, metric) !== null))
  return (
    <section className="proc-hearing-chart" aria-label={t('hearing.charts.teoae')}>
      <h3>{t('hearing.charts.teoae')}</h3>
      <div className="proc-hearing-table-wrap">
        <table className="table proc-hearing-table" aria-label={t('hearing.charts.teoae')}>
          <thead><tr><td />{ears.map((ear) => <th scope="col" key={ear}>{t(`hearing.ear.${ear}`)}</th>)}</tr></thead>
          <tbody>
            {metrics.map((metric) => <tr key={metric}>
              <th scope="row">{t(`hearing.charts.${metric}`)}</th>
              {ears.map((ear) => <td key={ear}>{numberText(teoaeValue(byEar.get(ear), metric))}</td>)}
            </tr>)}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** The caloric table as printed: SPN, the runs in printed order, "SD %" and "RU"; below it the printed line. */
function CaloricValues({ records, summary }: { records: CaloricRun[]; summary: CaloricSummary | null }) {
  const { t } = useTranslation('procedures')
  const runs = CALORIC_RUNS.flatMap(({ ear, temperatureC }) => records.filter((record) => record.ear === ear && record.temperatureC === temperatureC))
  const spontaneous = summary?.spontaneous ?? null
  const comparisons = COMPARISON_ROWS.flatMap((row) => {
    const values = comparisonOf(summary, row)
    return values ? [{ row, values }] : []
  })
  const label = (record: CaloricRun) => [
    t('hearing.grid.temperature', { temperature: record.temperatureC }),
    t(`hearing.grid.ear.${record.ear}`),
    // Air is the usual medium; only water is named.
    record.medium === 'water' ? t('hearing.grid.medium.water') : null,
  ].filter(Boolean).join(' · ')
  return (
    <>
      <div className="proc-hearing-table-wrap">
        <table className="table proc-hearing-table proc-hearing-caloric-values" aria-label={t('hearing.charts.caloric')}>
          <thead><tr>
            <td />
            <th scope="col">{t('hearing.grid.column.direction')}</th>
            <th scope="col">{t('hearing.charts.beats')}</th>
            <th scope="col">{t('hearing.charts.glp')}</th>
            <th scope="col">{t('hearing.charts.time')}</th>
          </tr></thead>
          <tbody>
            {spontaneous && hasNumbers(spontaneous) && <tr>
              <th scope="row">{t('hearing.charts.spontaneous')}</th>
              <td>{directionText(spontaneous.direction) || '—'}</td><td>{numberText(spontaneous.beats)}</td>
              <td>{numberText(spontaneous.glpDegPerSecond)}</td><td>{numberText(spontaneous.timeS)}</td>
            </tr>}
            {runs.map((record) => <tr key={`${record.ear}:${record.temperatureC}`}>
              <th scope="row">{label(record)}</th>
              <td>{directionText(record.direction) || '—'}</td><td>{numberText(record.beats)}</td>
              <td>{numberText(record.glpDegPerSecond)}</td><td>{numberText(record.timeS)}</td>
            </tr>)}
            {comparisons.map(({ row, values }) => <tr key={row}>
              <th scope="row">{t(`hearing.charts.${row === 'sd' ? 'sideDifference' : 'directionalPreponderance'}`)}</th>
              <td /><td>{numberText(values.beats)}</td><td>{numberText(values.glp)}</td><td>{numberText(values.timeS)}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
      {spontaneous?.considered !== null && spontaneous?.considered !== undefined && <p className="small muted proc-hearing-considered">
        {t('hearing.charts.consideredLine', { value: t(`hearing.grid.considered.${spontaneous.considered ? 'yes' : 'no'}`) })}
      </p>}
    </>
  )
}

const hasNumbers = (row: SpontaneousNystagmus) => [row.direction, row.beats, row.glpDegPerSecond, row.timeS].some((value) => value !== null)

function Caloric({ records, summary }: { records: CaloricRun[]; summary: CaloricSummary | null }) {
  const { t } = useTranslation('procedures')
  const theme = useChartTheme()
  const ordered = ears.flatMap((ear) => records
    .filter((record) => record.ear === ear && record.glpDegPerSecond !== null)
    .sort((a, b) => b.temperatureC - a.temperatureC))
  const describe = ({ ear, temperatureC, medium }: typeof ordered[number]) =>
    [t(`hearing.ear.${ear}`), `${numberText(temperatureC)} °C`, medium === 'water' ? t('hearing.grid.medium.water') : null].filter(Boolean).join(' · ')
  const option: EChartsOption = {
    textStyle: chartFont(theme),
    animation: false,
    grid: { top: 12, bottom: 54, left: 118, right: 22 },
    xAxis: {
      type: 'value', name: t('hearing.charts.glp'), nameLocation: 'middle', nameGap: 30,
      axisLabel: { formatter: numberText }, splitLine: { lineStyle: { color: theme.grid } },
    },
    yAxis: {
      type: 'category', inverse: true, data: ordered.map(describe),
      axisLabel: { fontSize: 10 },
      axisLine: { show: false, onZero: false }, axisTick: { show: false },
    },
    tooltip: { ...tooltip(theme), formatter: (event: unknown) => {
      const { dataIndex } = event as { dataIndex: number }
      const record = ordered[dataIndex]
      return record ? `${describe(record)} · ${numberText(record.glpDegPerSecond)} °/s` : ''
    } },
    series: [{
      type: 'bar', barMaxWidth: 17,
      data: ordered.map((record) => ({ value: record.glpDegPerSecond, itemStyle: { color: earColor(record.ear, theme) } })),
      markLine: { symbol: ['none', 'none'], silent: true, label: { show: false },
        lineStyle: { color: theme.axis, type: 'solid' }, data: [{ xAxis: 0 }] },
    }],
  }
  return (
    <section className="proc-hearing-chart" aria-label={t('hearing.charts.caloric')}>
      <h3>{t('hearing.charts.caloric')}</h3>
      {ordered.length > 0 ? <>
        <EChart className="proc-hearing-canvas" option={option} height={Math.max(172, 65 + ordered.length * 38)} ariaLabel={t('hearing.charts.caloric')} />
        <details className="proc-hearing-values">
          <summary>{t('hearing.charts.values')}</summary>
          <CaloricValues records={records} summary={summary} />
        </details>
      </> : <CaloricValues records={records} summary={summary} />}
    </section>
  )
}

export function HearingCharts({ data }: { data: HearingMeasurements }) {
  const summary = data.caloricSummary ?? null
  const caloric = data.caloric.length > 0 || summary !== null
  return (
    <div className="proc-hearing-charts">
      {data.audiogram.length > 0 && <Audiogram points={data.audiogram} />}
      {(data.teoae.length > 0 || caloric) && <div className="proc-hearing-summary-grid">
        {data.teoae.length > 0 && <Teoae records={data.teoae} />}
        {caloric && <Caloric records={data.caloric} summary={summary} />}
      </div>}
    </div>
  )
}
