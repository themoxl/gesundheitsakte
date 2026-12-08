/**
 * Egress preview ("Ausgangsvorschau", plan.md §8): shows exactly what would leave the server - provider, model,
 * host, size, system text, messages, image thumbnails with SHA-256, schema and the raw payload. "Senden" confirms
 * this package; the server sends it byte for byte (hash-checked). Reusable by every module.
 */
import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { formatBytes, formatDateTime } from '@/core/format'
import { Badge, Button, Dialog, Icon } from '@/core/ui'
import type { AiPreview } from './api'
import './ai.css'

export interface EgressPreviewDialogProps {
  preview: AiPreview | null
  open: boolean
  onConfirm: (preview: AiPreview) => void
  onCancel: () => void
  busy?: boolean
  error?: string | null
  title?: ReactNode
  /** Label of the confirm button (default "Senden") */
  confirmLabel?: string
}

/** The body of the preview (provider, note, messages, images, schema, exact payload) - reused by "Modell prüfen". */
export function EgressPreviewContent({ preview, children }: { preview: AiPreview; children?: ReactNode }) {
  const { t } = useTranslation('ai')
  const role = (r: string) => t(`preview.roles.${r}`, { defaultValue: r })
  return (
    <div className="ai-preview" data-testid="egress-preview">
      <div className="ai-preview-head">
        <strong>{preview.provider.name}</strong>
        <Badge tone={preview.provider.isLocal ? 'ok' : 'info'}>{preview.provider.isLocal ? t('local') : t('cloud')}</Badge>
        <span className="mono">{preview.provider.model}</span>
        <span className="muted">· {preview.provider.host}</span>
        <span className="muted">· {formatBytes(preview.bytes)}</span>
      </div>
      <div className="note-strip ki">
        <Icon name="info" />
        <p>{preview.provider.isLocal ? t('preview.noteLocal') : t('preview.noteCloud')}</p>
      </div>
      <p className="tiny muted">
        {t('preview.expires', { time: formatDateTime(preview.expiresAt) })} · SHA-256 <span className="mono">{preview.sha256.slice(0, 16)}…</span>
      </p>
      {preview.system && (
        <details className="ai-preview-block">
          <summary>{t('preview.system')}</summary>
          <pre className="ai-pre">{preview.system}</pre>
        </details>
      )}
      <section className="ai-preview-block" aria-label={t('preview.messages')}>
        <h4>{t('preview.messages')}</h4>
        {preview.messages.map((message, index) => (
          <div key={index} className="ai-preview-message" data-role={message.role}>
            <span className="eyebrow">{role(message.role)}</span>
            <pre className="ai-pre">{message.text}</pre>
          </div>
        ))}
      </section>
      {preview.images.length > 0 && (
        <section className="ai-preview-block" aria-label={t('preview.images')}>
          <h4>{t('preview.images', { count: preview.images.length })}</h4>
          <ul className="ai-preview-images">
            {preview.images.map((image, index) => (
              <li key={index}>
                {image.thumbnail ? <img src={image.thumbnail} alt={image.label || t('preview.image', { n: index + 1 })} /> : <span className="ai-thumb-missing" />}
                <span>{image.label || t('preview.image', { n: index + 1 })}</span>
                <span className="tiny muted">
                  {formatBytes(image.bytes)} · <span className="mono" title={image.sha256}>{image.sha256.slice(0, 12)}…</span>
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {preview.schema && (
        <details className="ai-preview-block">
          <summary>{t('preview.schema')}</summary>
          <pre className="ai-pre">{JSON.stringify(preview.schema, null, 2)}</pre>
        </details>
      )}
      <details className="ai-preview-block">
        <summary>{t('preview.payload')}</summary>
        <pre className="ai-pre" data-testid="egress-payload">
          {preview.payloadText}
        </pre>
      </details>
      {children}
    </div>
  )
}

export function EgressPreviewDialog({ preview, open, onConfirm, onCancel, busy, error, title, confirmLabel }: EgressPreviewDialogProps) {
  const { t } = useTranslation('ai')
  if (!preview) return null
  return (
    <Dialog
      open={open}
      width={780}
      title={title ?? t('preview.title')}
      onClose={onCancel}
      footer={
        <>
          <Button variant="ghost" onClick={onCancel} disabled={busy}>
            {t('common:actions.cancel')}
          </Button>
          <Button variant="primary" icon="upload" busy={busy} onClick={() => onConfirm(preview)}>
            {confirmLabel ?? t('preview.send')}
          </Button>
        </>
      }
    >
      <EgressPreviewContent preview={preview}>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
      </EgressPreviewContent>
    </Dialog>
  )
}
