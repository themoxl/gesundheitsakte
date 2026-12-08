/**
 * Source of a capture (design.md §3): the original page as image with `.src-mark` overlays from the word boxes.
 * The mark of the focused field is `.active`; marks of unconfirmed AI values are `.ki`. Clicking a mark focuses
 * its field. Positions are CSS variables in % of the page (boxes are normalised 0..1).
 */
import type { CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { cx, EmptyState, IconButton, LoadingLine } from '@/core/ui'
import type { CaptureDocumentDetail } from './api'

export interface SourceMark {
  pointer: string
  pageNo: number
  bbox: [number, number, number, number]
  ki: boolean
  /** Found by client-side search, not by the server check */
  fallback?: boolean
}

export interface SourcePaneProps {
  document: CaptureDocumentDetail | undefined
  loading: boolean
  page: number
  onPage: (page: number) => void
  marks: SourceMark[]
  activePointer: string | null
  onMarkClick: (pointer: string) => void
  labelFor: (pointer: string) => string
}

export function SourcePane({ document, loading, page, onPage, marks, activePointer, onMarkClick, labelFor }: SourcePaneProps) {
  const { t } = useTranslation('capture')
  if (loading) return <LoadingLine label={t('common:state.loading')} />
  if (!document) return <EmptyState compact icon="document" title={t('source.none')} text={t('source.noneHint')} />
  const pages = document.pages.length ? document.pages : []
  const current = pages.find((p) => p.pageNo === page) ?? pages[0]
  const onPageMarks = marks.filter((m) => current && m.pageNo === current.pageNo)
  return (
    <div className="rev-source">
      <div className="rev-source-bar">
        <IconButton icon="chevron-left" label={t('source.previous')} disabled={!current || current.pageNo <= 1} onClick={() => onPage((current?.pageNo ?? 1) - 1)} />
        <span className="small" aria-live="polite">
          {t('source.pageOf', { page: current?.pageNo ?? 0, count: pages.length })}
        </span>
        <IconButton
          icon="chevron-right"
          label={t('source.next')}
          disabled={!current || current.pageNo >= pages.length}
          onClick={() => onPage((current?.pageNo ?? 1) + 1)}
        />
        <span className="spacer" />
        <span className="tiny muted rev-source-title">{document.title || document.originalFilename}</span>
      </div>
      <div className="source-view">
        {current?.imageUrl ? (
          <div className="paper rev-paper">
            <img src={current.imageUrl} alt={t('source.pageAlt', { page: current.pageNo })} draggable={false} />
            {onPageMarks.map((mark) => {
              const [x0, y0, x1, y1] = mark.bbox
              const style = {
                '--mx': `${x0 * 100}%`,
                '--my': `${y0 * 100}%`,
                '--mw': `${Math.max(0.004, x1 - x0) * 100}%`,
                '--mh': `${Math.max(0.004, y1 - y0) * 100}%`,
              } as CSSProperties
              return (
                <button
                  key={`${mark.pointer}-${mark.fallback ? 'f' : 's'}`}
                  type="button"
                  className={cx('src-mark rev-mark', mark.ki && 'ki', mark.pointer === activePointer && 'active')}
                  style={style}
                  data-mark-pointer={mark.pointer}
                  aria-label={t('source.markLabel', { field: labelFor(mark.pointer) })}
                  title={labelFor(mark.pointer)}
                  onClick={() => onMarkClick(mark.pointer)}
                />
              )
            })}
          </div>
        ) : (
          <EmptyState compact icon="image" title={t('source.noImage')} />
        )}
      </div>
    </div>
  )
}
