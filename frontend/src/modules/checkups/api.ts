/**
 * Data access of the checkups module (typed client generated from the backend, `pnpm gen:api`).
 * Query keys start with the module id; mutations also invalidate `['thea']` (thea.md §8).
 */
import { api, unwrap, type Schemas } from '@/core/api'

export type CheckupEntry = Schemas['CheckupEntryRead']
export type CheckupEntryCreate = Schemas['CheckupEntryCreate']
export type CheckupEntryUpdate = Schemas['CheckupEntryUpdate']
export type CheckupRule = Schemas['CheckupRuleRead']
export type RuleStatus = Schemas['CheckupRuleStatusRead']
export type CheckupStatus = Schemas['CheckupStatusRead']
export type Bonus = Schemas['BonusRead']
export type BonusYear = Schemas['BonusYearRead']
export type Precision = CheckupEntry['precision']
export type CheckupState = RuleStatus['state']
export type LocalizedText = Schemas['LocalizedText']

export const checkupKeys = {
  all: ['checkups'] as const,
  rules: ['checkups', 'rules'] as const,
  entries: (personId: string) => ['checkups', 'entries', personId] as const,
  status: (personId: string) => ['checkups', 'status', personId] as const,
  bonus: (personId: string) => ['checkups', 'bonus', personId] as const,
  providers: ['checkups', 'providers'] as const,
  documents: (personId: string) => ['checkups', 'documents', personId] as const,
}

export const listRules = () => unwrap(api.GET('/api/v1/checkups/rules'))

export const listEntries = (personId: string) =>
  unwrap(api.GET('/api/v1/checkups/entries', { params: { query: { person_id: personId } } }))

export const getStatus = (personId: string) =>
  unwrap(api.GET('/api/v1/checkups/status', { params: { query: { person_id: personId } } }))

export const getBonus = (personId: string) =>
  unwrap(api.GET('/api/v1/checkups/bonus', { params: { query: { person_id: personId } } }))

export const createEntry = (body: CheckupEntryCreate) => unwrap(api.POST('/api/v1/checkups/entries', { body }))

export const updateEntry = (entryId: string, body: CheckupEntryUpdate) =>
  unwrap(api.PATCH('/api/v1/checkups/entries/{entry_id}', { params: { path: { entry_id: entryId } }, body }))

export const deleteEntry = (entryId: string) =>
  unwrap(api.DELETE('/api/v1/checkups/entries/{entry_id}', { params: { path: { entry_id: entryId } } }))

export const listProviders = () => unwrap(api.GET('/api/v1/providers'))

export const listDocuments = (personId: string) =>
  unwrap(api.GET('/api/v1/documents', { params: { query: { person_id: personId } } }))
