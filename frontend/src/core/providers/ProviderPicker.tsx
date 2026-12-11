/**
 * The facility field ("Einrichtung") of the forms: one input instead of a list plus a free-text field. Focusing
 * it lists the facilities of the record, typing narrows them, and a name that is not there yet is saved as a new
 * facility right from the list ("„…“ als neue Einrichtung speichern", Enter when nothing else matches).
 * Leaving the field with the exact name of a facility picks it; any other text stays a note of this entry only,
 * with a way to save it as a facility below the field. ARIA 1.2 combobox like the ICD field.
 * Records that cannot keep a name as free text (documents: `freeText={false}`) drop unmatched text on leaving.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useId, useMemo, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { api, errorMessage, unwrap, type Schemas } from '@/core/api'
import { cx, TextButton } from '@/core/ui'
import './provider-picker.css'

type Provider = Schemas['ProviderRead']

/** What the field holds: a facility of the record, or (without one) a name as free text. */
export interface ProviderChoice {
  providerId: string
  text: string
}

export interface ProviderPickerProps extends ProviderChoice {
  onChange: (choice: ProviderChoice) => void
  id?: string
  placeholder?: string
  disabled?: boolean
  /** The record can keep a name without a facility (default). Without, unmatched text is dropped on leaving. */
  freeText?: boolean
  'aria-invalid'?: boolean
  'aria-describedby'?: string
}

/** Facilities shown at once; the list scrolls, typing narrows it. */
const SHOWN = 50
export const providerPickerKey = ['providers', 'picker'] as const

const fold = (text: string) => text.toLocaleLowerCase('de').normalize('NFKD').replace(/\p{M}/gu, '').trim()

type Option = { kind: 'provider'; provider: Provider } | { kind: 'create'; name: string }

export function ProviderPicker({ providerId, text, onChange, id, placeholder, disabled, freeText: keepsText = true, ...aria }: ProviderPickerProps) {
  const { t } = useTranslation('providers')
  const queryClient = useQueryClient()
  const listId = useId()
  const [draft, setDraft] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const providers = useQuery({
    queryKey: providerPickerKey,
    queryFn: () => unwrap(api.GET('/api/v1/providers', { params: { query: { limit: 1000 } } })),
    staleTime: 60_000,
  })
  const all = useMemo(() => [...(providers.data?.items ?? [])].sort((a, b) => a.name.localeCompare(b.name, 'de')), [providers.data])
  // A facility saved here a moment ago is known before the list has been fetched again.
  const [created, setCreated] = useState<Provider | null>(null)
  const selected = all.find((provider) => provider.id === providerId) ?? (created?.id === providerId ? created : undefined)
  const shown = draft ?? (providerId ? (selected?.name ?? '') : text)
  const needle = fold(draft ?? '')
  const exact = needle ? all.find((provider) => fold(provider.name) === needle) : undefined

  const options = useMemo<Option[]>(() => {
    const matching = all.filter((provider) => !needle || fold(provider.name).includes(needle)).slice(0, SHOWN)
    const name = (draft ?? '').trim()
    return [
      ...matching.map((provider) => ({ kind: 'provider' as const, provider })),
      ...(name && !exact ? [{ kind: 'create' as const, name }] : []),
    ]
  }, [all, needle, draft, exact])
  const expanded = open && options.length > 0

  const create = useMutation({
    mutationFn: (name: string) => unwrap(api.POST('/api/v1/providers', { body: { name } })),
    onSuccess: async (provider) => {
      setCreated(provider)
      queryClient.setQueryData(providerPickerKey, (old: typeof providers.data) => (old ? { ...old, items: [...old.items, provider] } : old))
      onChange({ providerId: provider.id, text: '' })
      setDraft(null)
      setOpen(false)
      await queryClient.invalidateQueries({ queryKey: ['providers'] })
    },
  })

  const choose = (option: Option) => {
    if (option.kind === 'create') {
      create.mutate(option.name)
      return
    }
    onChange({ providerId: option.provider.id, text: '' })
    setDraft(null)
    setOpen(false)
  }

  /** Leaving the field: an exact name picks its facility, other text stays free text, nothing clears it. */
  const settle = () => {
    setOpen(false)
    if (draft === null) return
    const name = draft.trim()
    if (exact) onChange({ providerId: exact.id, text: '' })
    else if (!name) onChange({ providerId: '', text: '' })
    else if (keepsText) onChange({ providerId: '', text: name })
    setDraft(null)
  }

  const onKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setOpen(true)
      if (options.length) setActive((index) => (index + 1) % options.length)
    } else if (event.key === 'ArrowUp') {
      if (!options.length) return
      event.preventDefault()
      setActive((index) => (index <= 0 ? options.length - 1 : index - 1))
    } else if (event.key === 'Enter') {
      if (expanded && options[active]) {
        event.preventDefault() // picks the option, never submits the form
        choose(options[active])
      }
    } else if (event.key === 'Escape') {
      if (expanded) {
        event.preventDefault()
        event.stopPropagation()
      }
      setOpen(false)
    }
  }

  const freeText = keepsText && !providerId && draft === null && text.trim() !== ''

  return (
    <div className="provider-picker">
      <input
        id={id}
        className="input"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={expanded}
        aria-controls={listId}
        aria-activedescendant={expanded && options[active] ? `${listId}-${active}` : undefined}
        aria-invalid={aria['aria-invalid']}
        aria-describedby={aria['aria-describedby']}
        autoComplete="off"
        value={shown}
        placeholder={placeholder ?? t('picker.placeholder')}
        disabled={disabled || create.isPending}
        onChange={(event) => {
          setDraft(event.target.value)
          setActive(0)
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
        onBlur={settle}
        onKeyDown={onKey}
      />
      <ul id={listId} role="listbox" aria-label={t('picker.list')} className="provider-picker-list" hidden={!expanded}>
        {options.map((option, index) => (
          <li
            key={option.kind === 'provider' ? option.provider.id : 'create'}
            id={`${listId}-${index}`}
            role="option"
            aria-selected={index === active}
            className={cx('provider-picker-option', index === active && 'is-active', option.kind === 'create' && 'is-create')}
            onMouseDown={(event) => event.preventDefault()}
            onMouseEnter={() => setActive(index)}
            onClick={() => choose(option)}
          >
            {option.kind === 'provider' ? (
              <>
                <span className="provider-picker-name">{option.provider.name}</span>
                {option.provider.specialty && <span className="tiny muted">{option.provider.specialty}</span>}
              </>
            ) : (
              <span className="provider-picker-name">{t('picker.create', { name: option.name })}</span>
            )}
          </li>
        ))}
      </ul>
      {freeText && (
        <p className="tiny muted provider-picker-note">
          {t('picker.freeText')}{' '}
          <TextButton disabled={disabled || create.isPending} onClick={() => create.mutate(text.trim())}>
            {t('picker.saveFreeText')}
          </TextButton>
        </p>
      )}
      {create.error && (
        <p className="field-error" role="alert">
          {errorMessage(create.error, t)}
        </p>
      )}
    </div>
  )
}
