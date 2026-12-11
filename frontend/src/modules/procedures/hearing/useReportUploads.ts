/**
 * Link photos/PDFs of a printout to an examination as reports (`procedure --report--> document`): new files are
 * uploaded first as documents of kind `examination_report`, files already in the record are linked as they are.
 * Used by the start step and by "Foto hinzufügen".
 */
import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { errorMessage } from '@/core/api'
import { bodyKeys } from '@/core/body/api'
import { useUploader } from '@/core/documents/UploadDialog'
import { useToast } from '@/core/ui'
import { addReport, procedureKeys, type Procedure } from '../api'

type Target = Pick<Procedure, 'id' | 'personId' | 'reports'>

export function useReportUploads() {
  const { t } = useTranslation('procedures')
  const queryClient = useQueryClient()
  const toast = useToast()
  const { upload, busy } = useUploader()

  /** Links the documents in order and returns the ids that are linked now (already linked ones included). */
  const link = async (procedure: Target, documentIds: string[]): Promise<string[]> => {
    const alreadyLinked = new Set(procedure.reports.map((report) => report.id))
    const linked: string[] = []
    for (const id of [...new Set(documentIds)]) {
      if (alreadyLinked.has(id)) {
        linked.push(id)
        continue
      }
      try {
        const updated = await addReport(procedure.id, id)
        queryClient.setQueryData(procedureKeys.detail(procedure.id), updated)
        linked.push(id)
      } catch (error) {
        toast(`${t('hearing.original.linkFailed')} ${errorMessage(error, t)}`, { tone: 'error' })
      }
    }
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: procedureKeys.all }),
      queryClient.invalidateQueries({ queryKey: ['thea'] }),
      queryClient.invalidateQueries({ queryKey: ['timeline'] }),
      queryClient.invalidateQueries({ queryKey: bodyKeys.all }),
    ])
    return linked
  }

  /**
   * Uploads the files and links them after the documents already in the record (`existing`). Returns the ids of
   * the linked documents in that order (duplicates of linked ones included).
   */
  const uploadAndLink = async (
    procedure: Target,
    files: File[],
    documentDate?: string | null,
    existing: string[] = [],
  ): Promise<string[]> => {
    const uploaded = files.length > 0 ? await upload(files, { personId: procedure.personId, kind: 'examination_report', documentDate }) : []
    return link(procedure, [...existing, ...uploaded])
  }

  return { uploadAndLink, busy: busy > 0 }
}
