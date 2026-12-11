import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'
import { installFakeApi } from '@/test/fakeApi'
import { renderApp } from '@/test/renderApp'
import { ProviderPicker, type ProviderChoice } from './ProviderPicker'

/** Invented facilities only. */
const provider = (id: string, name: string, specialty: string | null = null) => ({
  id,
  name,
  kind: 'praxis',
  specialty,
  address: null,
  phone: null,
  email: null,
  website: null,
  notes: null,
  createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-01T00:00:00Z',
})
const PROVIDERS = [provider('hno', 'HNO-Praxis Beispiel', 'HNO'), provider('haus', 'Hausarztpraxis Muster')]

/** A form in miniature: the field and what it currently holds. */
function Form({ initial = { providerId: '', text: '' } }: { initial?: ProviderChoice }) {
  const [choice, setChoice] = useState(initial)
  return (
    <form aria-label="Formular">
      <label htmlFor="facility">Einrichtung</label>
      <ProviderPicker id="facility" {...choice} onChange={setChoice} />
      <output aria-label="Gewählt">{choice.providerId ? `id:${choice.providerId}` : `text:${choice.text}`}</output>
      <button type="button">Weiter</button>
    </form>
  )
}

function install() {
  const stored = [...PROVIDERS]
  return installFakeApi({
    'GET /api/v1/providers': () => ({ items: stored, total: stored.length }),
    'POST /api/v1/providers': ({ body }) => {
      const created = provider('neu', (body as { name: string }).name)
      stored.push(created)
      return created
    },
  })
}
const render = (initial?: ProviderChoice) => renderApp('/form', [{ path: 'form', element: <Form initial={initial} /> }])
const field = () => screen.findByRole('combobox', { name: 'Einrichtung' }, { timeout: 10000 })
const value = () => screen.getByLabelText('Gewählt').textContent

describe('facility field: pick one of the record or save a new one', () => {
  it('lists the facilities, narrows them while typing and picks one', async () => {
    install()
    render()
    const input = await field()
    fireEvent.focus(input)
    const list = within(await screen.findByRole('listbox', { name: 'Einrichtungen' }))
    await waitFor(() => expect(list.getAllByRole('option').map((option) => option.textContent)).toEqual(['Hausarztpraxis Muster', 'HNO-Praxis BeispielHNO']))
    fireEvent.change(input, { target: { value: 'hno' } })
    expect(list.getAllByRole('option').map((option) => option.textContent)).toEqual(['HNO-Praxis BeispielHNO', '„hno“ als neue Einrichtung speichern'])
    fireEvent.click(list.getByRole('option', { name: /HNO-Praxis Beispiel/ }))
    expect(value()).toBe('id:hno')
    expect(input).toHaveValue('HNO-Praxis Beispiel')
  })

  it('saves a name that is not there yet as a new facility, also with Enter', async () => {
    const api = install()
    render()
    const input = await field()
    fireEvent.focus(input)
    await screen.findByRole('listbox', { name: 'Einrichtungen' })
    fireEvent.change(input, { target: { value: 'Augenpraxis Erfunden' } })
    expect(screen.getByRole('option', { name: '„Augenpraxis Erfunden“ als neue Einrichtung speichern' })).toBeInTheDocument()
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(value()).toBe('id:neu'))
    expect(api.calls.find((call) => call.method === 'POST' && call.path === '/api/v1/providers')?.body).toEqual({ name: 'Augenpraxis Erfunden' })
    expect(input).toHaveValue('Augenpraxis Erfunden')
  })

  it('leaving the field: the exact name picks its facility, other text stays a note with a way to save it', async () => {
    const api = install()
    render()
    const input = await field()
    fireEvent.focus(input)
    await screen.findByRole('listbox', { name: 'Einrichtungen' })
    fireEvent.change(input, { target: { value: 'hausarztpraxis muster ' } })
    fireEvent.blur(input)
    expect(value()).toBe('id:haus')

    fireEvent.focus(input)
    fireEvent.change(input, { target: { value: 'Dr. Erfunden' } })
    fireEvent.blur(input)
    expect(value()).toBe('text:Dr. Erfunden')
    expect(screen.getByText('Nur bei diesem Eintrag vermerkt.')).toBeInTheDocument()
    expect(api.calls.some((call) => call.method === 'POST')).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Als Einrichtung speichern' }))
    await waitFor(() => expect(value()).toBe('id:neu'))
    expect(screen.queryByText('Nur bei diesem Eintrag vermerkt.')).not.toBeInTheDocument()

    fireEvent.focus(input)
    fireEvent.change(input, { target: { value: '' } })
    fireEvent.blur(input)
    expect(value()).toBe('text:')
  })

  it('shows a stored free-text name as it is', async () => {
    install()
    render({ providerId: '', text: 'Praxis aus dem Brief' })
    expect(await field()).toHaveValue('Praxis aus dem Brief')
    expect(screen.getByRole('button', { name: 'Als Einrichtung speichern' })).toBeInTheDocument()
  })
})
