/**
 * Active person (person switcher). `useActivePerson()` -> { person, personId, persons, setPersonId }.
 * Persisted per device (`gesundheitsakte.person.v1`). Pages scope their data to `personId`.
 */
import { useQuery } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, unwrap, type Schemas } from '@/core/api'
import { useAuth } from '@/core/auth/AuthProvider'

export type Person = Schemas['PersonRead']

const STORAGE_KEY = 'gesundheitsakte.person.v1'
export const personKeys = { all: ['persons'] as const }

interface PersonState {
  persons: Person[]
  person: Person | null
  personId: string | null
  setPersonId: (id: string) => void
  loading: boolean
}

const PersonContext = createContext<PersonState>({
  persons: [],
  person: null,
  personId: null,
  setPersonId: () => {},
  loading: false,
})

function readStored(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY)
  } catch {
    return null
  }
}

export function usePersonsQuery(enabled = true) {
  return useQuery({
    queryKey: personKeys.all,
    queryFn: () => unwrap(api.GET('/api/v1/persons')),
    enabled,
  })
}

export function PersonProvider({ children }: { children: ReactNode }) {
  const { authenticated } = useAuth()
  const query = usePersonsQuery(authenticated)
  const [stored, setStored] = useState<string | null>(readStored)
  const persons = useMemo(() => query.data?.items ?? [], [query.data])
  const person = persons.find((p) => p.id === stored) ?? persons[0] ?? null

  useEffect(() => {
    if (person && person.id !== stored) setStored(person.id)
  }, [person, stored])

  const setPersonId = useCallback((id: string) => {
    setStored(id)
    try {
      localStorage.setItem(STORAGE_KEY, id)
    } catch {
      /* storage blocked */
    }
  }, [])

  const value = useMemo<PersonState>(
    () => ({ persons, person, personId: person?.id ?? null, setPersonId, loading: query.isPending && authenticated }),
    [persons, person, setPersonId, query.isPending, authenticated],
  )
  return <PersonContext.Provider value={value}>{children}</PersonContext.Provider>
}

export function useActivePerson(): PersonState {
  return useContext(PersonContext)
}
