/**
 * "Schon in der Akte": photos and PDFs of the record that can become the printout of a hearing test, so a photo
 * filed under Dokumente before is linked instead of uploaded again. Offered are files of the printout kinds that
 * belong to no examination yet; the ones placed at the ear come first and are ticked from the start, other recent
 * files follow on request. Used by the start step and by the photo side of the hearing page.
 */
import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Schemas } from '@/core/api'
import { useBodyRefs, type BodyQuery } from '@/core/body/api'
import { thumbUrl } from '@/core/documents/api'
import { formatDate } from '@/core/format'
import { TextButton } from '@/core/ui'
import { listDocuments, listProcedures, procedureKeys } from '../api'
import './record-pick.css'

/** Document kinds a printout of a hearing test is filed under (the capture kind reads the same ones). */
const PRINTOUT_KINDS = new Set(['examination_report', 'photo', 'other', 'letter'])
const AT_THE_EAR: BodyQuery = { area: 'ear' }
/** How many other files of the record are offered besides the ones at the ear. */
const OTHERS_SHOWN = 12

export type RecordFile = Schemas['DocumentRead']

export const dayOf = (file: RecordFile) => file.documentDate ?? file.createdAt.slice(0, 10)
const isPrintout = (file: RecordFile) =>
  file.status === 'ready' && PRINTOUT_KINDS.has(file.kind) && (file.mime.startsWith('image/') || file.mime === 'application/pdf')

export function useRecordPick(personId: string) {
  const [ticked, setTicked] = useState<string[] | null>(null)
  const [showOthers, setShowOthers] = useState(false)
  const documents = useQuery({ queryKey: procedureKeys.documents(personId), queryFn: () => listDocuments(personId) })
  const procedures = useQuery({ queryKey: procedureKeys.list(personId), queryFn: () => listProcedures(personId) })
  const atEar = useBodyRefs(personId, 'document', AT_THE_EAR)
  const { suggested, others } = useMemo(() => {
    if (!documents.data || !procedures.data || !atEar.data) return { suggested: [], others: [] }
    const inExamination = new Set(procedures.data.items.flatMap((procedure) => procedure.reports.map((report) => report.id)))
    const free = documents.data.items
      .filter((file) => isPrintout(file) && !inExamination.has(file.id))
      .sort((a, b) => dayOf(b).localeCompare(dayOf(a)) || b.createdAt.localeCompare(a.createdAt))
    return {
      suggested: free.filter((file) => atEar.data.has(file.id)),
      others: free.filter((file) => !atEar.data.has(file.id)).slice(0, OTHERS_SHOWN),
    }
  }, [documents.data, procedures.data, atEar.data])
  /** Ticked files; until the first change, the ones at the ear. */
  const picked = ticked ?? suggested.map((file) => file.id)
  const offered = [...suggested, ...others]
  return {
    suggested,
    others,
    /** Anything to offer at all (the files at the ear or other ones). */
    any: offered.length > 0,
    shown: showOthers ? offered : suggested,
    showOthers,
    setShowOthers,
    picked,
    pickedFiles: offered.filter((file) => picked.includes(file.id)),
    toggle: (id: string) => setTicked(picked.includes(id) ? picked.filter((other) => other !== id) : [...picked, id]),
  }
}

export type RecordPickState = ReturnType<typeof useRecordPick>

export function RecordPick({ pick, disabled }: { pick: RecordPickState; disabled?: boolean }) {
  const { t } = useTranslation('procedures')
  return (
    <>
      {pick.shown.length > 0 && (
        <fieldset className="stack proc-record" disabled={disabled}>
          <legend className="small">{t('hearing.start.fromRecord')}</legend>
          <ul className="list-plain stack">
            {pick.shown.map((file) => (
              <li key={file.id}>
                <label className="row proc-record-doc">
                  <input type="checkbox" checked={pick.picked.includes(file.id)} onChange={() => pick.toggle(file.id)} />
                  <img src={thumbUrl(file.id, 1, 96)} alt="" loading="lazy" />
                  <span className="grow stack proc-record-text">
                    <span className="proc-record-name">{file.title || file.originalFilename}</span>
                    <span className="tiny muted">{formatDate(dayOf(file))}</span>
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>
      )}
      {!pick.showOthers && pick.others.length > 0 && (
        <p className="small">
          <TextButton disabled={disabled} onClick={() => pick.setShowOthers(true)}>
            {t(pick.suggested.length > 0 ? 'hearing.start.moreFromRecord' : 'hearing.start.chooseFromRecord')}
          </TextButton>
        </p>
      )}
    </>
  )
}
