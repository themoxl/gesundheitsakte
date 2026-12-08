/**
 * Scan one package for the medicine cabinet or record multiple packages received for a medication.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { formatNumber, todayIso } from '@/core/format'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { useTheaContext } from '@/core/thea'
import { Badge, Button, Checkbox, DateInput, EmptyState, Field, Icon, IconButton, Input, KeyValue, LoadingLine, Panel, Select, useToast } from '@/core/ui'
import { BarcodeScanner, formatPzn } from '@/modules/medications/shared'
import {
  createItem,
  createReceipt,
  invalidateAfterChange,
  listLinkableMedications,
  listLocations,
  parseScan,
  pharmacyKeys,
  putPzn,
  type ExpiryPrecision,
  type PharmacyItem,
  type PharmacyReceiptPackage,
  type ScanCheck,
  type ScanParseResult,
} from './api'
import { inventoryQuery, type PharmacyInventory } from '@/modules/medications/shared/inventory'
import { PhotoCapture } from './PhotoCapture'
import { expiryText, fromApiExpiry, OwnerBadge, parseAmount, amountInput, pharmacyError, toApiExpiry, useWriteAccess } from './shared'
import './pharmacy.css'

const SCAN_FORMATS = ['data_matrix', 'code_39', 'pzn', 'ean_13'] as const
const MAX_PACKAGES = 50

interface Scanned {
  raw: string
  result: ScanParseResult
}

interface ReceiptDraft {
  key: number
  item: PharmacyReceiptPackage
  learnPzn: boolean
}

function sameProduct(
  a: Pick<PharmacyReceiptPackage, 'pzn' | 'gtin'>,
  b: Pick<PharmacyReceiptPackage, 'pzn' | 'gtin'>,
): boolean {
  return Boolean((a.pzn && a.pzn === b.pzn) || (a.gtin && a.gtin === b.gtin))
}

const rememberProduct = (item: PharmacyReceiptPackage) => putPzn(item.pzn!, {
  name: item.name,
  strength: item.strength,
  form: item.form,
  packSize: item.quantity,
  packUnit: item.unit,
})

/** Scan checks are technical (code readable, check digits): problems in the info tone, never alarm colours. */
function ScanChecks({ checks }: { checks: ScanCheck[] }) {
  const { t } = useTranslation('pharmacy')
  const problems = checks.filter((c) => c.status !== 'ok')
  const passed = checks.filter((c) => c.status === 'ok')
  return (
    <div className="stack pha-checks">
      {problems.map((check, index) => (
        <div key={`${check.rule}-${index}`} className="note-strip info" role="status">
          <Icon name="info" />
          <p>
            <strong>{t(check.status === 'fail' ? 'scan.checkFail' : 'scan.checkWarn')}:</strong> {check.message}
          </p>
        </div>
      ))}
      {passed.length > 0 && (
        <div className="row wrap">
          {passed.map((check, index) => (
            <Badge key={`${check.rule}-${index}`} tone="neutral">
              <span aria-hidden="true">✓</span> {check.message}
            </Badge>
          ))}
        </div>
      )}
    </div>
  )
}

function Duplicates({ items }: { items: PharmacyItem[] }) {
  const { t } = useTranslation('pharmacy')
  const { persons } = useActivePerson()
  if (items.length === 0) return null
  return (
    <div className="note-strip warning pha-duplicates" role="note">
      <Icon name="alert" />
      <div>
        <p>
          <strong>{t('scan.duplicate')}</strong>
        </p>
        <ul className="list-plain">
          {items.map((item) => (
            <li key={item.id} className="row wrap">
              <Link to={`/pharmacy?item=${item.id}`}>{item.name}</Link>
              <span className="muted small num">{expiryText(item)}</span>
              <OwnerBadge personId={item.personId} persons={persons} />
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

interface ScanFormProps {
  scanned: Scanned | null
  owner: string
  onOwnerChange: (owner: string) => void
  onSaved: () => void
  onDiscard: () => void
  receipt?: {
    name: string
    availableCount: number
    expectedPzn?: string | null
    previous?: PharmacyReceiptPackage
    location?: string | null
    onAdd: (item: PharmacyReceiptPackage, learnPzn: boolean) => void
  }
  duplicate?: boolean
}

function ScanForm({ scanned, owner, onOwnerChange, onSaved, onDiscard, receipt, duplicate }: ScanFormProps) {
  const { t } = useTranslation('pharmacy')
  const queryClient = useQueryClient()
  const toast = useToast()
  const { person, persons } = useActivePerson()
  const access = useWriteAccess()
  const datalistId = useId()
  const { suggestion, known, scan } = scanned?.result ?? {}
  const pzn = scan?.checks.some((c) => c.rule === 'pzn_check_digit' && c.status === 'fail') ? null : suggestion?.pzn
  const initialPrecision: ExpiryPrecision = suggestion?.expiryPrecision ?? 'month'
  const previous = receipt?.previous
  const title = t(scanned ? 'scan.formTitle' : 'receipt.manual')

  const [name, setName] = useState(suggestion?.name ?? previous?.name ?? (scanned ? '' : receipt?.name ?? ''))
  const [strength, setStrength] = useState(suggestion?.strength ?? previous?.strength ?? '')
  const [form, setForm] = useState(suggestion?.form ?? previous?.form ?? '')
  const [precision, setPrecision] = useState<ExpiryPrecision>(initialPrecision)
  const [expiry, setExpiry] = useState(fromApiExpiry(initialPrecision, suggestion?.expiry))
  const [quantity, setQuantity] = useState(amountInput(suggestion?.quantity ?? previous?.quantity))
  const [unit, setUnit] = useState(known?.packUnit ?? previous?.unit ?? suggestion?.unit ?? 'Stück')
  const [location, setLocation] = useState(receipt?.location ?? '')
  const [batch, setBatch] = useState(suggestion?.batch?.slice(0, 40) ?? '')
  const [count, setCount] = useState('1')
  const [photoPending, setPhotoPending] = useState(false)
  const [photoExpiry, setPhotoExpiry] = useState(false)
  const [productConfirmed, setProductConfirmed] = useState(false)
  const [medicationId, setMedicationId] = useState('')
  const [invalid, setInvalid] = useState<'name' | 'quantity' | 'expiry' | 'count' | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const productMismatch = Boolean(receipt?.expectedPzn && pzn && receipt.expectedPzn !== pzn)
  const blocked = duplicate || photoPending || (productMismatch && !productConfirmed)

  const locations = useQuery({ queryKey: pharmacyKeys.locations, queryFn: listLocations })
  const medications = useQuery({
    queryKey: pharmacyKeys.medications(owner),
    queryFn: () => listLinkableMedications(owner),
    enabled: owner !== '' && !receipt,
  })

  const save = useMutation({
    mutationFn: async (draft: PharmacyReceiptPackage) => {
      const item = await createItem(draft)
      let learned = true
      if (!known && pzn) {
        try {
          await rememberProduct(draft)
        } catch {
          learned = false
        }
      }
      return { item, learned }
    },
    onSuccess: async ({ item, learned }) => {
      await invalidateAfterChange(queryClient)
      if (!learned) toast(t('scan.pznLearnFailed'), { tone: 'info' })
      toast(t('toast.scanSaved', { name: item.name }))
      onSaved()
    },
    onError: (error) => setProblem(pharmacyError(error, t)),
  })

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (blocked || save.isPending) return
    setProblem(null)
    if (!name.trim()) return setInvalid('name')
    const amount = parseAmount(quantity)
    if (amount === undefined || (amount !== null && amount > 100000)) return setInvalid('quantity')
    const expiryIso = expiry ? toApiExpiry(precision, expiry) : null
    if (expiry && !expiryIso) return setInvalid('expiry')
    const packageCount = receipt && !suggestion?.serial ? Number(count) : 1
    if (receipt && (!Number.isInteger(packageCount) || packageCount < 1 || packageCount > receipt.availableCount)) {
      return setInvalid('count')
    }
    setInvalid(null)
    const item: PharmacyReceiptPackage = {
      personId: owner || null,
      name: name.trim(),
      pzn: pzn ?? null,
      gtin: suggestion?.gtin && suggestion.gtin.length <= 14 ? suggestion.gtin : null,
      batch: batch.trim() || null,
      serial: suggestion?.serial?.slice(0, 40) ?? null,
      expiry: expiryIso,
      expiryPrecision: expiryIso ? precision : null,
      quantity: amount,
      unit: unit.trim() || 'Stück',
      strength: strength.trim() || null,
      form: form.trim() || null,
      location: location.trim() || null,
      medicationId: owner ? medicationId || null : null,
      source: scanned ? 'scan' : 'manual',
      rawCode: scanned?.raw.slice(0, 400) ?? null,
    }
    if (receipt) receipt.onAdd({ ...item, count: packageCount }, !known && !!pzn)
    else save.mutate(item)
  }

  const changeExpiry = (value: string) => {
    setExpiry(value)
    setPhotoExpiry(false)
  }

  const changePrecision = (next: ExpiryPrecision) => {
    const iso = toApiExpiry(precision, expiry)
    changeExpiry(iso ? fromApiExpiry(next, iso) : '')
    setPrecision(next)
  }

  const canChoosePerson = !!person && person.canWrite
  const medicationOptions = (medications.data ?? []).map((m) => ({
    value: m.medicationId,
    label: m.scheduleLabel ? `${m.name} · ${m.scheduleLabel}` : m.name,
  }))
  const productFields = (
    <>
      <Field
        label={t('fields.name')}
        hint={known ? t('scan.nameKnown') : pzn ? t('scan.nameUnknownHint') : undefined}
        error={invalid === 'name' ? t('form.nameRequired') : undefined}
      >
        <Input value={name} onChange={(e) => setName(e.target.value)} maxLength={300} autoFocus={!name} className="pha-input-lg" />
      </Field>
      <div className="field-row">
        <Field label={t('fields.strength')}>
          <Input value={strength} onChange={(e) => setStrength(e.target.value)} maxLength={120} />
        </Field>
        <Field label={t('fields.form')}>
          <Input value={form} onChange={(e) => setForm(e.target.value)} maxLength={120} />
        </Field>
      </div>
    </>
  )

  return (
    <form className="pha-scan-form stack" onSubmit={submit} aria-label={title} noValidate>
      <div className="pha-form-head">
        <h2>{title}</h2>
        {!receipt && (
          <>
            <span className="muted small">{t('form.for')}</span>
            <OwnerBadge personId={owner || null} persons={persons} />
          </>
        )}
      </div>
      {!receipt && (
        <div className="seg pha-owner" role="group" aria-label={t('fields.owner')}>
          {canChoosePerson && (
            <button type="button" aria-pressed={owner === person.id} disabled={photoPending || save.isPending} onClick={() => onOwnerChange(person.id)}>
              {person.displayName}
            </button>
          )}
          <button type="button" aria-pressed={owner === ''} onClick={() => onOwnerChange('')} disabled={!access.household || photoPending || save.isPending}>
            {t('owner.household')}
          </button>
        </div>
      )}

      {receipt && (known || previous) ? (
        <details className="pha-product" open={invalid === 'name' || undefined}>
          <summary>{[name || t('fields.name'), strength, form].filter(Boolean).join(' · ')}</summary>
          <div className="stack">{productFields}</div>
        </details>
      ) : productFields}
      {productMismatch && (
        <div className="note-strip warning">
          <Icon name="alert" />
          <div className="stack">
            <p>{t('receipt.productMismatch', { scanned: formatPzn(pzn), expected: formatPzn(receipt?.expectedPzn) })}</p>
            <Checkbox
              label={t('receipt.confirmProduct', { name: receipt?.name })}
              checked={productConfirmed}
              onChange={(event) => setProductConfirmed(event.target.checked)}
            />
          </div>
        </div>
      )}

      {scanned && !suggestion?.expiry && !expiry && (
        <div className="note-strip info" role="note">
          <Icon name="info" />
          <p>{t('scan.noExpiry')}</p>
        </div>
      )}
      <div className="field-row">
        <Field label={t('expiry.precision.label')}>
          <Select
            value={precision}
            onChange={(e) => changePrecision(e.target.value as ExpiryPrecision)}
            options={(['month', 'day'] as const).map((value) => ({ value, label: t(`expiry.precision.${value}`) }))}
          />
        </Field>
        {precision === 'month' ? (
          <Field label={t('fields.expiryMonth')} hint={t('form.monthHint')} error={invalid === 'expiry' ? t('form.expiryInvalid') : undefined}>
            <Input type="month" value={expiry} onChange={(e) => changeExpiry(e.target.value)} placeholder="2027-03" />
          </Field>
        ) : (
          <Field label={t('fields.expiryDay')} error={invalid === 'expiry' ? t('form.expiryInvalid') : undefined}>
            <DateInput value={expiry} onValueChange={(value) => changeExpiry(value ?? '')} />
          </Field>
        )}
      </div>
      {photoExpiry && <p className="muted small" role="status">{t('photo.expiryUsed')}</p>}
      {!suggestion?.expiry && !duplicate && (
        <PhotoCapture
          key={owner}
          personId={owner || (person?.canWrite ? person.id : null)}
          onWorkingChange={setPhotoPending}
          onExpiry={(value) => {
            setPrecision(value.precision)
            setExpiry(fromApiExpiry(value.precision, value.expiry))
            setPhotoExpiry(true)
          }}
        />
      )}
      {receipt && !suggestion?.batch && (
        <Field label={t('fields.batch')}>
          <Input value={batch} onChange={(event) => setBatch(event.target.value)} maxLength={40} />
        </Field>
      )}
      <div className="field-row">
        <Field label={t('fields.quantity')} error={invalid === 'quantity' ? t('form.numberInvalid') : undefined}>
          <Input value={quantity} onChange={(e) => setQuantity(e.target.value)} inputMode="decimal" />
        </Field>
        <Field label={t('fields.unit')}>
          <Input value={unit} onChange={(e) => setUnit(e.target.value)} maxLength={40} />
        </Field>
      </div>
      {receipt && !suggestion?.serial && (
        <Field
          label={t('receipt.count')}
          hint={t('receipt.countHint')}
          error={invalid === 'count' ? t('receipt.countInvalid', { max: receipt.availableCount }) : undefined}
        >
          <Input
            type="number" inputMode="numeric" min={1} max={receipt.availableCount} step={1}
            className="pha-input-short" value={count} onChange={(event) => setCount(event.target.value)}
          />
        </Field>
      )}
      <Field label={t('fields.location')} hint={t('form.locationHint')}>
        <Input value={location} onChange={(e) => setLocation(e.target.value)} maxLength={120} list={datalistId} />
      </Field>
      <datalist id={datalistId}>
        {(locations.data ?? []).map((value) => (
          <option key={value} value={value} />
        ))}
      </datalist>
      {!receipt && owner !== '' && medicationOptions.length > 0 && (
        <Field label={t('fields.medication')} hint={t('form.medicationHint')}>
          <Select
            value={medicationId}
            onChange={(e) => setMedicationId(e.target.value)}
            options={medicationOptions}
            placeholder={t('form.medicationNone')}
          />
        </Field>
      )}
      {problem && (
        <p className="field-error" role="alert">
          {problem}
        </p>
      )}
      <div className="row wrap pha-form-actions">
        <Button type="submit" variant="primary" size="large" icon={receipt ? 'plus' : 'check'} busy={save.isPending} disabled={blocked}>
          {t(receipt ? 'receipt.add' : 'scan.save')}
        </Button>
        <Button variant="ghost" onClick={onDiscard} disabled={photoPending || save.isPending}>
          {t('scan.discard')}
        </Button>
      </div>
    </form>
  )
}

function ScanResult({ scanned }: { scanned: Scanned }) {
  const { t } = useTranslation('pharmacy')
  const { scan, duplicates } = scanned.result
  const rows: Array<[string, ReactNode]> = [
    [t('scan.formatLabel'), t(`scan.format.${scan.format}`)],
    [t('fields.pzn'), scan.pzn ? <span className="mono">{formatPzn(scan.pzn)}</span> : '–'],
    [t('fields.batch'), scan.batch ? <span className="mono">{scan.batch}</span> : '–'],
    [t('fields.expiry'), <span className="num">{expiryText(scan)}</span>],
  ]
  if (scan.serial) rows.push([t('fields.serial'), <span className="mono">{scan.serial}</span>])
  return (
    <>
      <KeyValue items={rows} />
      <ScanChecks checks={scan.checks} />
      <Duplicates items={duplicates} />
    </>
  )
}

function ReceiptQueue({ drafts, count, receivedOn, remove, changeDate, save, busy, canSave }: {
  drafts: ReceiptDraft[]
  count: number
  receivedOn: string
  remove: (key: number) => void
  changeDate: (value: string) => void
  save: () => void
  busy: boolean
  canSave: boolean
}) {
  const { t } = useTranslation('pharmacy')
  return (
    <Panel title={t('receipt.queued', { count })} className="pha-receipt" bodyClassName="stack">
      <ul className="list-plain pha-receipt-list">
        {drafts.map(({ key, item }, index) => (
          <li key={key} className="row pha-receipt-line">
            <div>
              <strong>{item.count ?? 1} × {item.name}</strong>
              <div className="row wrap muted small pha-receipt-meta">
                {item.quantity != null && (
                  <span>{t('receipt.itemAmount', {
                    count: item.count ?? 1, amount: formatNumber(item.quantity), unit: item.unit,
                  })}</span>
                )}
                <span>{item.expiry
                  ? t('receipt.itemExpiry', { date: expiryText({ expiry: item.expiry, expiryPrecision: item.expiryPrecision ?? null }) })
                  : t('states.unknown')}</span>
                {item.batch && <span>{t('receipt.itemBatch', { batch: item.batch })}</span>}
                {item.serial && <span className="mono">{item.serial}</span>}
              </div>
            </div>
            <IconButton
              icon="x" label={t('receipt.remove', { name: item.name, position: index + 1 })}
              disabled={busy} onClick={() => remove(key)}
            />
          </li>
        ))}
      </ul>
      <div className="row wrap pha-receipt-save">
        <Field label={t('receipt.receivedOn')}>
          <DateInput
            value={receivedOn} onValueChange={(value) => changeDate(value ?? '')}
            max={todayIso()} disabled={busy}
          />
        </Field>
        <Button variant="primary" size="large" icon="check" busy={busy} disabled={!canSave} onClick={save}>
          {t('receipt.save')}
        </Button>
      </div>
    </Panel>
  )
}

function PackageScan({ inventory }: { inventory?: PharmacyInventory }) {
  const { t } = useTranslation('pharmacy')
  const { person, persons, setPersonId } = useActivePerson()
  const personId = inventory?.personId ?? person?.id ?? null
  const access = useWriteAccess()
  const queryClient = useQueryClient()
  const toast = useToast()
  const navigate = useNavigate()
  const back = inventory ? `/medications?medication=${encodeURIComponent(inventory.medicationId)}` : '/pharmacy'
  const title = t(inventory ? 'receipt.title' : 'scan.title')
  const [scanned, setScanned] = useState<Scanned | null>(null)
  const [manual, setManual] = useState(false)
  const [scanActive, setScanActive] = useState(!inventory)
  const [standalonePhotoWorking, setStandalonePhotoWorking] = useState(false)
  const scanLocked = useRef(false)
  const [owner, setOwnerState] = useState<string>(person?.canWrite ? person.id : '')
  const ownerTouched = useRef(false)
  const [drafts, setDrafts] = useState<ReceiptDraft[]>([])
  const [receivedOn, setReceivedOn] = useState(todayIso)
  const nextDraft = useRef(0)
  const receiptId = useRef<string | null>(null)
  const setOwner = (value: string) => {
    ownerTouched.current = true
    setOwnerState(value)
  }

  // default owner = active person (persons may load after the first render, or the person is switched);
  // a deliberate "Haushalt" choice is kept for the next packages
  useEffect(() => {
    setOwnerState((current) => (ownerTouched.current && current === '' ? current : person?.canWrite ? person.id : ''))
  }, [person])

  const parse = useMutation({
    mutationFn: async (raw: string) => ({ raw, result: await parseScan(raw) }),
    onSuccess: (value) => setScanned(value),
  })
  const parseMutate = parse.mutate
  const onDetect = useCallback((raw: string) => {
    if (scanLocked.current) return
    scanLocked.current = true
    setScanActive(false)
    parseMutate(raw)
  }, [parseMutate])
  const onStandalonePhotoWorking = useCallback((working: boolean) => {
    setStandalonePhotoWorking(working)
    if (working) {
      scanLocked.current = true
      setScanActive(false)
    }
  }, [])

  const save = useMutation({
    mutationFn: async () => {
      receiptId.current ??= Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) => byte.toString(16).padStart(2, '0')).join('')
      return createReceipt(inventory!.medicationId, {
        id: receiptId.current,
        receivedOn,
        packages: drafts.map(({ item }) => item),
      })
    },
    onSuccess: async (receipt) => {
      const products = new Map<string, PharmacyReceiptPackage>()
      for (const { item, learnPzn } of drafts) {
        if (learnPzn && item.pzn && !products.has(item.pzn)) products.set(item.pzn, item)
      }
      const learned = await Promise.allSettled([...products.values()].map(rememberProduct))
      await invalidateAfterChange(queryClient)
      if (learned.some((result) => result.status === 'rejected')) toast(t('scan.pznLearnFailed'), { tone: 'info' })
      toast(t('receipt.saved', { count: receipt.packageCount }))
      setPersonId(inventory!.personId)
      navigate(back)
    },
  })

  useTheaContext({
    module: 'pharmacy',
    screen: 'scan',
    personId,
    entities: (scanned?.result.duplicates ?? []).map((i) => ({ type: 'pharmacy_item', id: i.id, label: i.name })),
    selection: null,
    viewText: inventory ? `${title} › ${inventory.name}` : `${t('nav.title')} › ${title}`,
  })

  const next = () => {
    setScanned(null)
    setManual(false)
    parse.reset()
  }

  const startScan = () => {
    parse.reset()
    scanLocked.current = false
    setScanActive(true)
  }
  const startManual = () => {
    parse.reset()
    scanLocked.current = true
    setScanActive(false)
    setManual(true)
  }
  const add = (item: PharmacyReceiptPackage, learnPzn: boolean) => {
    const key = ++nextDraft.current
    setDrafts((current) => [...current, { key, item, learnPzn }])
    save.reset()
    next()
  }
  const suggestion = scanned?.result.suggestion
  const previous = suggestion ? [...drafts].reverse().find(({ item }) => sameProduct(item, suggestion))?.item : undefined
  const duplicateInDraft = !!suggestion?.serial && drafts.some(({ item }) =>
    item.serial === suggestion.serial && sameProduct(item, suggestion))
  const duplicate = duplicateInDraft || !!scanned?.result.duplicates.length
  const count = drafts.reduce((total, { item }) => total + (item.count ?? 1), 0)
  const reviewing = !!scanned || manual
  const canAdd = !reviewing && !standalonePhotoWorking && !parse.isPending && !save.isPending && count < MAX_PACKAGES

  if (inventory ? !access.canWrite(inventory.personId) : !access.any) {
    return (
      <Page title={title} breadcrumb={<Link to={back}>{inventory?.name ?? t('nav.title')}</Link>}>
        <EmptyState icon="box" title={t(inventory ? 'receipt.readOnly' : 'scan.readOnly')} />
      </Page>
    )
  }

  return (
    <Page
      title={title}
      breadcrumb={<Link to={back} onClick={() => { if (inventory) setPersonId(inventory.personId) }}>
        {inventory ? t('receipt.back') : t('nav.title')}
      </Link>}
    >
      <div className="pha-scan stack">
        {inventory && (
          <div className="row wrap pha-receipt-heading">
            <h2>{inventory.name}</h2>
            <OwnerBadge personId={inventory.personId} persons={persons} />
          </div>
        )}
        {canAdd && (
          <>
            <div className="row wrap pha-form-actions">
              {!scanActive && (
                <Button variant={count > 0 ? 'default' : 'primary'} size="large" icon="scan" onClick={startScan}>
                  {t(count ? 'receipt.scanNext' : 'receipt.scan')}
                </Button>
              )}
              {inventory && (
                <Button variant="ghost" icon="pencil" onClick={startManual}>{t('receipt.manual')}</Button>
              )}
            </div>
            {scanActive && <BarcodeScanner formats={[...SCAN_FORMATS]} onDetect={onDetect} autoStart allowManual hint={t('scan.hint')} />}
          </>
        )}
        {parse.isPending && <LoadingLine label={t('scan.parsing')} />}
        {parse.error && (
          <div className="note-strip info" role="status">
            <Icon name="info" />
            <p>{pharmacyError(parse.error, t)}</p>
          </div>
        )}
        {reviewing && (
          <section className="panel pha-scan-result" aria-label={t(scanned ? 'scan.resultTitle' : 'receipt.manual')}>
            <div className="panel-body stack">
              {scanned && <ScanResult scanned={scanned} />}
              {duplicateInDraft && (
                <div className="note-strip warning" role="status">
                  <Icon name="alert" />
                  <p>{t('receipt.queuedDuplicate')}</p>
                </div>
              )}
              <ScanForm
                scanned={scanned}
                owner={inventory?.personId ?? owner}
                onOwnerChange={setOwner}
                onSaved={next}
                onDiscard={next}
                duplicate={duplicate}
                receipt={inventory ? {
                  name: inventory.name,
                  expectedPzn: inventory.pzn,
                  availableCount: MAX_PACKAGES - count,
                  previous,
                  location: drafts.at(-1)?.item.location,
                  onAdd: add,
                } : undefined}
              />
            </div>
          </section>
        )}
        {inventory && count > 0 && (
          <ReceiptQueue
            drafts={drafts} count={count} receivedOn={receivedOn} busy={save.isPending}
            canSave={!reviewing && !parse.isPending && !!receivedOn && receivedOn <= todayIso()}
            remove={(key) => { setDrafts((current) => current.filter((entry) => entry.key !== key)); save.reset() }}
            changeDate={(value) => { setReceivedOn(value); save.reset() }}
            save={() => { scanLocked.current = true; setScanActive(false); save.mutate() }}
          />
        )}
        {save.error && <p className="note-strip info" role="alert">{pharmacyError(save.error, t)}</p>}
        {!inventory && !reviewing && !parse.isPending && (
          <PhotoCapture personId={personId} onWorkingChange={onStandalonePhotoWorking} />
        )}
        <p className="muted tiny">{t('recordOnly')}</p>
      </div>
    </Page>
  )
}

function MedicationReceiptPage({ medicationId }: { medicationId: string }) {
  const { t } = useTranslation('pharmacy')
  const inventory = useQuery(inventoryQuery(medicationId))
  if (inventory.data) return <PackageScan inventory={inventory.data} />
  return (
    <Page title={t('receipt.title')} breadcrumb={<Link to="/medications">{t('medications:nav.title')}</Link>}>
      {inventory.isPending
        ? <LoadingLine label={t('common:state.loading')} />
        : <p className="note-strip info" role="status">{pharmacyError(inventory.error, t)}</p>}
    </Page>
  )
}

export default function ScanPage() {
  const [params] = useSearchParams()
  const medicationId = params.get('medication')
  return medicationId ? <MedicationReceiptPage key={medicationId} medicationId={medicationId} /> : <PackageScan />
}
