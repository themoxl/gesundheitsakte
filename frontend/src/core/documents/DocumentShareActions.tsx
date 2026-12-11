/**
 * „Teilen“ and „Herunterladen“ for an original file, e.g. to send a finding to a doctor from the phone.
 * „Teilen“ only appears where the browser can share files (Web Share API); it loads the original and opens the
 * system share sheet. Cancelling the sheet is silent; any other failure shows a short note and downloads instead.
 * „Herunterladen“ stays a plain `<a download>` link, so the Android app shell's DownloadListener (session cookie,
 * saves to Downloads) keeps handling it; that WebView has no `navigator.share`, so the shell only shows this one.
 */
import { useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Button, cx, Icon, useToast } from '@/core/ui'
import { canShareFile, downloadUrl, fetchFile, isAbortError, startDownload } from './fileShare'
import './documents.css'

export interface DocumentShareActionsProps {
  /** URL of the original file (`fileUrl` of a document) */
  url: string
  /** Original file name: name of the shared and of the downloaded file */
  filename: string
  mime: string
  /** Title offered to the share target (e.g. the document title) */
  title?: string
  size?: 'small' | 'normal'
}

export function DocumentShareActions({ url, filename, mime, title, size = 'normal' }: DocumentShareActionsProps) {
  const { t } = useTranslation('documents')
  const toast = useToast()
  const shareable = useMemo(() => canShareFile(filename, mime), [filename, mime])
  const [busy, setBusy] = useState(false)
  // Sharing the same file again (another app) needs no second download.
  const loaded = useRef<{ url: string; file: File } | null>(null)

  const share = async () => {
    setBusy(true)
    try {
      let file = loaded.current?.url === url ? loaded.current.file : null
      if (!file) {
        file = await fetchFile(url, filename, mime)
        loaded.current = { url, file }
      }
      await navigator.share({ files: [file], title: title || filename })
    } catch (error) {
      if (isAbortError(error)) return
      toast(t('share.failed'), { tone: 'info' })
      startDownload(url, filename)
    } finally {
      setBusy(false)
    }
  }

  return (
    <span className="doc-share-actions">
      {shareable && (
        <Button icon="share" size={size} busy={busy} onClick={() => void share()}>
          {t('common:actions.share')}
        </Button>
      )}
      <a className={cx('btn', size === 'small' && 'small')} href={downloadUrl(url)} download={filename}>
        <Icon name="download" />
        {t('common:actions.download')}
      </a>
    </span>
  )
}
