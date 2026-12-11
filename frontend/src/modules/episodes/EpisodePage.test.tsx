import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { modules } from '@/core/registry'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { buildFeverOption, medicationColors } from './FeverChart'
import episodesModule from './index'
import { fakeDetail, fakeEpisode } from './testFixtures'

const theme = {
  axis: '#111111',
  grid: 'rgba(0,0,0,.1)',
  series: ['#000001', '#000002', '#000003', '#000004', '#000005', '#000006'],
  band: '',
  bandLine: '',
  out: '#ff0000',
  event: '#ee0000',
  zoneWarn: '',
  zoneDanger: '',
  tooltipBg: '#000',
  tooltipFg: '#fff',
  font: 'sans-serif',
}

describe('episodes module', () => {
  it('is registered with routes, tiles and widget', () => {
    expect(modules.map((m) => m.id)).toContain('episodes')
    expect(episodesModule.routes?.map((r) => r.path)).toEqual(['episodes', 'episodes/:episodeId'])
    expect(episodesModule.quickCapture?.map((tile) => tile.id)).toEqual(['episodes-fever', 'episodes-administration', 'episodes-symptom'])
    expect(episodesModule.quickCapture?.every((tile) => typeof tile.sheet === 'function')).toBe(true)
    expect(episodesModule.dashboardWidgets?.[0].component).toBeTypeOf('function')
  })

  it('renders the episode page with fever curve, last administration and no next-dose wording', async () => {
    const api = installFakeApi({ 'GET /api/v1/episodes/e1/detail': () => fakeDetail() })
    renderApp('/episodes/e1')
    expect(await screen.findByRole('heading', { name: 'Fieber' }, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByTestId('epi-fever-chart')).toBeInTheDocument()
    const last = screen.getAllByTestId('epi-last-administration')[0]
    expect(last).toHaveTextContent('Letzte Gabe: Fiebersaft 1 Messlöffel vor 4 h 10 min')
    expect(screen.getAllByText('läuft seit 2 Tagen 6 Stunden').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Husten').length).toBeGreaterThan(0)
    expect(screen.getAllByText('aus Vitalwerten').length).toBeGreaterThan(0)
    const text = document.body.textContent ?? ''
    expect(text).not.toMatch(/nächste|next dose|nächstmöglich/i)
    await waitFor(
      () =>
        expect(
          api.calls.find(
            (c) => c.path === '/api/v1/thea/statements' && (c.body as { module: string; screen: string }).module === 'episodes',
          )?.body,
        ).toMatchObject({ screen: 'detail', entities: [{ type: 'episode', id: 'e1' }] }),
      { timeout: 10000 },
    )
  })

  it('renders the list page', async () => {
    installFakeApi({
      'GET /api/v1/episodes': () => ({ items: [fakeEpisode(), fakeEpisode({ id: 'e0', title: 'Erkältung', status: 'closed', endedAt: '2026-10-05T17:00:00Z' })], total: 2 }),
    })
    renderApp('/episodes')
    expect(await screen.findByText('Erkältung', {}, { timeout: 10000 })).toBeInTheDocument()
    expect(screen.getByText('läuft')).toBeInTheDocument()
    expect(screen.getAllByText('39,4 °C').length).toBe(2)
  })

  it('stores the notes on the selected symptom and keeps episode notes separate', async () => {
    const api = installFakeApi({ 'GET /api/v1/episodes/e1/detail': () => fakeDetail() })
    renderApp('/episodes/e1')
    await screen.findByRole('heading', { name: 'Fieber' }, { timeout: 10000 })
    fireEvent.click(screen.getByRole('row', { name: /Husten/ }))
    fireEvent.click(screen.getByRole('tab', { name: 'Notizen' }))
    const editor = await screen.findByRole('form', { name: 'Neue Notiz' })
    fireEvent.change(within(editor).getByRole('textbox', { name: /Notiz schreiben/ }), { target: { value: 'Demo-Frage zum Symptom' } })
    fireEvent.click(within(editor).getByRole('button', { name: 'Notiz speichern' }))
    await waitFor(() => expect(api.calls.find((c) => c.path === '/api/v1/notes' && c.method === 'POST')?.body).toMatchObject({ targetType: 'episode_symptom', targetId: 's1', text: 'Demo-Frage zum Symptom' }))
    fireEvent.click(screen.getByRole('row', { name: /39,4/ }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'observation' && c.query.get('target_id') === 'o2')).toBe(true))
    fireEvent.click(screen.getByRole('row', { name: /Fiebersaft/ }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'episode_administration' && c.query.get('target_id') === 'a1')).toBe(true))
    fireEvent.click(screen.getByRole('tab', { name: 'Episodennotizen' }))
    await waitFor(() => expect(api.calls.some((c) => c.path === '/api/v1/notes' && c.query.get('target_type') === 'episode' && c.query.get('target_id') === 'e1')).toBe(true))
  })

  it('builds a time-axis chart with administration marks and symptom rows, no zones', () => {
    const detail = fakeDetail()
    const second = { ...detail.administrations[0], id: 'a2', medicationLabel: 'Zäpfchen' }
    const option = buildFeverOption(
      { startedAt: detail.episode.startedAt, endedAt: null, readings: detail.readings, administrations: [...detail.administrations, second], symptoms: detail.symptoms },
      theme,
      { temperature: 'Temperatur', symptoms: 'Symptome', administration: 'Gabe' },
    )
    const xAxes = option.xAxis as Array<{ type: string; min: number; max: number }>
    expect(xAxes.map((x) => x.type)).toEqual(['time', 'time'])
    expect(xAxes[0].min).toBe(xAxes[1].min)
    const series = option.series as Array<{ type: string; smooth?: boolean; markLine?: { data: Array<{ lineStyle: { color: string; type: string } }> }; markArea?: unknown }>
    expect(series[0]).toMatchObject({ type: 'line', smooth: false })
    expect(series[0].markArea).toBeUndefined()
    expect(series[0].markLine?.data.map((d) => d.lineStyle.color)).toEqual(['#ee0000', '#000002'])
    expect(series[0].markLine?.data.every((d) => d.lineStyle.type === 'dashed')).toBe(true)
    expect(series[1].type).toBe('scatter')
    expect(medicationColors([...detail.administrations, second], theme).get('Zäpfchen')).toBe('#000002')
  })
})
