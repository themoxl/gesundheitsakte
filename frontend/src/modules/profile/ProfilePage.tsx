/**
 * Persönliche Übersicht of the active person: Stammdaten (persons API), Versicherungen und Karten, Behandler,
 * Ausweise und Pässe (this module) and "Notfall auf einen Blick" (summary contract, read-only) as panels in the
 * middle; details, forms and notes in the right sidebar (docs/design.md: no modals for details).
 * Deep links: /profile?insurance=<id> | ?care=<id> | ?pass=<id> (entity URLs of the backend).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useSearchParams } from 'react-router-dom'
import { errorMessage } from '@/core/api'
import { useLayout } from '@/core/layout/LayoutProvider'
import { ContextPanel, Page } from '@/core/layout/Portals'
import { NotesPanel } from '@/core/notes'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Button, Dialog, EmptyState, LoadingLine, Panel, PersonBadge, useToast } from '@/core/ui'
import {
  deleteCareMember,
  deleteInsurance,
  deletePass,
  invalidateProfile,
  listCareTeam,
  listInsurances,
  listPasses,
  profileKeys,
  type CareMember,
  type Insurance,
  type Pass,
} from './api'
import { BasicsCard, BasicsForm } from './Basics'
import { CareDetails, CareForm, CareList } from './CareTeam'
import { EmergencyGlance } from './EmergencyGlance'
import { InsuranceDetails, InsuranceForm, InsuranceList } from './Insurances'
import { PassDetails, PassForm, PassList } from './Passes'
import './profile.css'

type Section = 'basics' | 'insurance' | 'care' | 'pass'
type ItemSection = Exclude<Section, 'basics'>

interface Selection {
  section: Section
  /** `null` = create (or the basics form) */
  id: string | null
  editing: boolean
}

const ENTITY_TYPES: Record<ItemSection, string> = {
  insurance: 'profile_insurance',
  care: 'profile_care_member',
  pass: 'profile_pass',
}
const ITEM_SECTIONS: ItemSection[] = ['insurance', 'care', 'pass']

function selectionFromParams(params: URLSearchParams): Selection | null {
  for (const section of ITEM_SECTIONS) {
    const id = params.get(section)
    if (id) return { section, id, editing: false }
  }
  return null
}

function ListState<T>({
  query,
  empty,
  children,
}: {
  query: { isPending: boolean; isError: boolean; error: unknown; data?: { items: T[] } }
  empty: ReactNode
  children: (items: T[]) => ReactNode
}) {
  const { t } = useTranslation('profile')
  if (query.isPending) return <LoadingLine label={t('loading')} />
  if (query.isError) return <EmptyState compact error icon="alert" title={t('loadError')} text={errorMessage(query.error, t, 'profile')} />
  const items = query.data?.items ?? []
  return items.length === 0 ? <>{empty}</> : <>{children(items)}</>
}

export default function ProfilePage() {
  const { t } = useTranslation('profile')
  const { person } = useActivePerson()
  const { openContext } = useLayout()
  const personId = person?.id ?? null
  const canWrite = person?.canWrite ?? false
  const queryClient = useQueryClient()
  const toast = useToast()
  const [searchParams] = useSearchParams()
  const [selection, setSelection] = useState<Selection | null>(() => selectionFromParams(searchParams))
  const [tab, setTab] = useState('details')
  const [confirmDelete, setConfirmDelete] = useState(false)

  useEffect(() => {
    const fromUrl = selectionFromParams(searchParams)
    if (fromUrl) {
      setSelection(fromUrl)
      setTab('details')
    }
  }, [searchParams])

  // another person was chosen in the switcher: nothing of the previous person stays selected
  const [shownPerson, setShownPerson] = useState(personId)
  if (shownPerson !== personId) {
    setShownPerson(personId)
    setSelection(null)
  }

  const enabled = personId !== null
  const insurances = useQuery({ queryKey: profileKeys.insurances(personId ?? ''), queryFn: () => listInsurances(personId!), enabled })
  const care = useQuery({ queryKey: profileKeys.care(personId ?? ''), queryFn: () => listCareTeam(personId!), enabled })
  const passes = useQuery({ queryKey: profileKeys.passes(personId ?? ''), queryFn: () => listPasses(personId!), enabled })
  const insuranceItems = useMemo(() => insurances.data?.items ?? [], [insurances.data])
  const careItems = useMemo(() => care.data?.items ?? [], [care.data])
  const passItems = useMemo(() => passes.data?.items ?? [], [passes.data])

  const selectedInsurance = selection?.section === 'insurance' ? (insuranceItems.find((i) => i.id === selection.id) ?? null) : null
  const selectedCare = selection?.section === 'care' ? (careItems.find((i) => i.id === selection.id) ?? null) : null
  const selectedPass = selection?.section === 'pass' ? (passItems.find((i) => i.id === selection.id) ?? null) : null
  const selectedItem = selectedInsurance ?? selectedCare ?? selectedPass
  const selectedLabel = selectedInsurance
    ? selectedInsurance.company
    : selectedCare
      ? selectedCare.provider.name
      : selectedPass
        ? (selectedPass.label ?? t(`passKind.${selectedPass.kind}`))
        : ''

  useTheaContext({
    module: 'profile',
    screen: 'overview',
    personId,
    // labels only (company, provider, kind) - never member/card/IK numbers
    entities: [
      ...insuranceItems.map((i) => ({ type: ENTITY_TYPES.insurance, id: i.id, label: i.company })),
      ...careItems.map((c) => ({ type: ENTITY_TYPES.care, id: c.id, label: c.provider.name })),
      ...passItems.map((p) => ({ type: ENTITY_TYPES.pass, id: p.id, label: t(`passKind.${p.kind}`) })),
    ].slice(0, 60),
    selection:
      selection && selection.section !== 'basics' && selectedItem
        ? { type: ENTITY_TYPES[selection.section], id: selectedItem.id, label: selectedLabel }
        : null,
    viewText: selectedLabel ? `${t('nav.title')} › ${selectedLabel}` : t('nav.title'),
  })

  const remove = useMutation({
    mutationFn: async () => {
      if (!selection?.id) return
      if (selection.section === 'insurance') await deleteInsurance(selection.id)
      else if (selection.section === 'care') await deleteCareMember(selection.id)
      else if (selection.section === 'pass') await deletePass(selection.id)
    },
    onSuccess: async () => {
      setConfirmDelete(false)
      setSelection(null)
      await invalidateProfile(queryClient)
      toast(t('common:state.deleted'))
    },
    onError: (error) => toast(errorMessage(error, t, 'profile'), { tone: 'error' }),
  })

  if (!person) return <EmptyState icon="users" title={t('noPerson')} />

  const open = (section: Section, id: string | null, editing: boolean) => {
    openContext()
    setSelection({ section, id, editing })
    setTab('details')
  }
  const close = () => setSelection(null)
  const view = (section: ItemSection) => (saved: { id: string }) => open(section, saved.id, false)
  const formProps = { personId: person.id, personName: person.displayName, personColor: person.color }
  const hasFamilyDoctor = careItems.some((c) => c.role === 'hausarzt' || c.role === 'kinderarzt')
  const addButton = (section: ItemSection, label: string) =>
    canWrite ? (
      <Button size="small" icon="plus" onClick={() => open(section, null, true)}>
        {label}
      </Button>
    ) : null
  const emptyAction = (section: ItemSection, label: string) =>
    canWrite ? (
      <Button icon="plus" onClick={() => open(section, null, true)}>
        {label}
      </Button>
    ) : undefined

  let details: ReactNode
  if (selection?.section === 'basics' && canWrite) {
    details = <BasicsForm key={person.id} person={person} onDone={close} />
  } else if (selection?.section === 'insurance' && (selection.editing || selectedInsurance)) {
    details =
      selection.editing && canWrite ? (
        <InsuranceForm
          key={selection.id ?? 'new'}
          {...formProps}
          insurance={selectedInsurance}
          suggestPrimary={!insuranceItems.some((i) => i.isPrimary)}
          onSaved={view('insurance')}
          onCancel={() => (selection.id ? open('insurance', selection.id, false) : close())}
        />
      ) : selectedInsurance ? (
        <InsuranceDetails
          insurance={selectedInsurance}
          canWrite={canWrite}
          onEdit={() => open('insurance', selectedInsurance.id, true)}
          onDelete={() => setConfirmDelete(true)}
        />
      ) : null
  } else if (selection?.section === 'care' && (selection.editing || selectedCare)) {
    details =
      selection.editing && canWrite ? (
        <CareForm
          key={selection.id ?? 'new'}
          {...formProps}
          member={selectedCare}
          defaultRole={hasFamilyDoctor ? 'facharzt' : 'hausarzt'}
          onSaved={view('care')}
          onCancel={() => (selection.id ? open('care', selection.id, false) : close())}
        />
      ) : selectedCare ? (
        <CareDetails member={selectedCare} canWrite={canWrite} onEdit={() => open('care', selectedCare.id, true)} onDelete={() => setConfirmDelete(true)} />
      ) : null
  } else if (selection?.section === 'pass' && (selection.editing || selectedPass)) {
    details =
      selection.editing && canWrite ? (
        <PassForm
          key={selection.id ?? 'new'}
          {...formProps}
          pass={selectedPass}
          onSaved={view('pass')}
          onCancel={() => (selection.id ? open('pass', selection.id, false) : close())}
        />
      ) : selectedPass ? (
        <PassDetails pass={selectedPass} canWrite={canWrite} onEdit={() => open('pass', selectedPass.id, true)} onDelete={() => setConfirmDelete(true)} />
      ) : null
  }
  details ??= (
    <div className="stack">
      <p className="muted small">{t('noSelection')}</p>
      {!canWrite && <p className="muted small">{t('readOnly')}</p>}
    </div>
  )

  const select = (section: ItemSection) => (item: Insurance | CareMember | Pass) => open(section, item.id, false)
  const selectedId = (section: ItemSection) => (selection?.section === section ? selection.id : null)

  return (
    <Page title={t('title')} actions={<PersonBadge name={person.displayName} color={person.color} />}>
      <div className="prf-grid">
        <Panel
          className="prf-panel"
          title={t('basics.title')}
          actions={
            <>
              <Button size="small" icon="note" onClick={() => { setSelection(null); setTab('notes'); openContext() }}>
                {t('common:shell.tabs.notes')}
              </Button>
              {canWrite && (
                <Button size="small" icon="pencil" onClick={() => open('basics', null, true)}>
                  {t('common:actions.edit')}
                </Button>
              )}
            </>
          }
        >
          <BasicsCard person={person} />
        </Panel>

        <Panel className="prf-panel" title={t('insurance.title')} actions={addButton('insurance', t('add'))}>
          <ListState query={insurances} empty={<EmptyState compact icon="shield" title={t('insurance.empty')} action={emptyAction('insurance', t('insurance.emptyAction'))} />}>
            {(items) => <InsuranceList items={items} selectedId={selectedId('insurance')} onSelect={select('insurance')} />}
          </ListState>
        </Panel>

        <Panel className="prf-panel" title={t('care.title')} actions={addButton('care', t('add'))}>
          <ListState query={care} empty={<EmptyState compact icon="stethoscope" title={t('care.empty')} action={emptyAction('care', t('care.emptyAction'))} />}>
            {(items) => <CareList items={items} selectedId={selectedId('care')} onSelect={select('care')} />}
          </ListState>
        </Panel>

        <Panel className="prf-panel" title={t('pass.title')} actions={addButton('pass', t('add'))}>
          <ListState query={passes} empty={<EmptyState compact icon="box" title={t('pass.empty')} action={emptyAction('pass', t('pass.emptyAction'))} />}>
            {(items) => <PassList items={items} selectedId={selectedId('pass')} onSelect={select('pass')} />}
          </ListState>
        </Panel>

        <Panel
          className="prf-panel"
          title={t('glance.title')}
          actions={
            <Link className="btn small" to="/emergency">
              {t('glance.edit')}
            </Link>
          }
        >
          <EmergencyGlance person={person} />
        </Panel>
      </div>

      <ContextPanel
        initiallyOpen={false}
        selectionKey={selection ? `${selection.section}:${selection.id ?? 'new'}:${selection.editing}` : null}
        active={tab}
        onActiveChange={setTab}
        tabs={[
          { id: 'details', content: details },
          {
            id: 'notes',
            content:
              selection && selection.section !== 'basics' && selectedItem ? (
                <NotesPanel key={`${selection.section}:${selectedItem.id}`} targetType={ENTITY_TYPES[selection.section]} targetId={selectedItem.id} canWrite={canWrite} />
              ) : !selection || selection.section === 'basics' ? (
                <div className="stack">
                  <h4>{t('notes.person', { name: person.displayName })}</h4>
                  <NotesPanel key={person.id} targetType="person" targetId={person.id} canWrite={canWrite} />
                </div>
              ) : (
                <p className="muted small">{t('notes.selectFirst')}</p>
              ),
          },
        ]}
      />

      <Dialog
        open={confirmDelete && selectedItem !== null}
        title={t(`${selection?.section ?? 'insurance'}.deleteTitle`)}
        onClose={() => setConfirmDelete(false)}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmDelete(false)}>
              {t('common:actions.cancel')}
            </Button>
            <Button variant="danger-primary" busy={remove.isPending} onClick={() => remove.mutate()}>
              {t('common:actions.delete')}
            </Button>
          </>
        }
      >
        <p>{t(`${selection?.section ?? 'insurance'}.deleteText`, { name: selectedLabel })}</p>
      </Dialog>
    </Page>
  )
}
