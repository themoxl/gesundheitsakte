/**
 * ICD-10-GM code field with suggestions from the locally imported classification
 * (`GET /api/v1/conditions/icd10gm?q=`). The field stays free text: whatever is printed on the letter
 * ("J45.0 G", "M54.5 R") is kept; picking a suggestion only fills the official code.
 * ARIA 1.2 combobox: listbox + aria-activedescendant, arrow keys, Enter picks, Escape closes.
 */
import { useQuery } from '@tanstack/react-query'
import { useEffect, useId, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { cx } from '@/core/ui'
import { conditionKeys, searchIcd, type IcdCode } from './api'

export const ICD_DEBOUNCE_MS = 250

export interface IcdAutocompleteProps {
  value: string
  onChange: (value: string) => void
  /** A suggestion was picked (the code field is already updated) */
  onPick?: (code: IcdCode) => void
  id?: string
  placeholder?: string
  disabled?: boolean
  'aria-invalid'?: boolean
  'aria-describedby'?: string
}

function useDebounced(value: string, ms: number): string {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), ms)
    return () => window.clearTimeout(timer)
  }, [value, ms])
  return debounced
}

export function IcdAutocomplete({ value, onChange, onPick, id, placeholder, disabled, ...aria }: IcdAutocompleteProps) {
  const { t } = useTranslation('conditions')
  const listId = useId()
  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(-1)
  const query = useDebounced(value.trim(), ICD_DEBOUNCE_MS)
  const suggestions = useQuery({
    queryKey: conditionKeys.icd(query),
    queryFn: () => searchIcd(query),
    enabled: open && query.length >= 2,
    staleTime: 300_000,
  })
  const items = open && query.length >= 2 ? (suggestions.data ?? []) : []
  const expanded = items.length > 0

  useEffect(() => setActive(-1), [query])

  const pick = (code: IcdCode) => {
    onChange(code.code)
    onPick?.(code)
    setOpen(false)
    setActive(-1)
  }

  const onKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setOpen(true)
      if (items.length) setActive((i) => (i + 1) % items.length)
    } else if (event.key === 'ArrowUp') {
      if (!items.length) return
      event.preventDefault()
      setActive((i) => (i <= 0 ? items.length - 1 : i - 1))
    } else if (event.key === 'Enter') {
      if (expanded && active >= 0) {
        event.preventDefault() // picks the option, never submits the form
        pick(items[active])
      }
    } else if (event.key === 'Escape') {
      if (expanded) {
        event.preventDefault()
        event.stopPropagation()
      }
      setOpen(false)
    }
  }

  return (
    <div className="cond-ac">
      <input
        id={id}
        className="input mono"
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={expanded}
        aria-controls={listId}
        aria-activedescendant={expanded && active >= 0 ? `${listId}-${active}` : undefined}
        aria-invalid={aria['aria-invalid']}
        aria-describedby={aria['aria-describedby']}
        autoComplete="off"
        spellCheck={false}
        value={value}
        placeholder={placeholder}
        disabled={disabled}
        onChange={(e) => {
          onChange(e.target.value)
          setOpen(true)
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={onKey}
      />
      <ul id={listId} role="listbox" aria-label={t('icd.suggestions')} className="cond-ac-list" hidden={!expanded}>
        {items.map((item, index) => (
          <li
            key={item.code}
            id={`${listId}-${index}`}
            role="option"
            aria-selected={index === active}
            className={cx('cond-ac-option', index === active && 'is-active')}
            onMouseDown={(e) => e.preventDefault()}
            onMouseEnter={() => setActive(index)}
            onClick={() => pick(item)}
          >
            <span className="mono cond-ac-code">{item.code}</span>
            <span className="cond-ac-title">{item.title}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}
