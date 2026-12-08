/** "Markierte Bilder": marked slices with thumbnail, series, slice number and comment preview; a click jumps there. */
import { useTranslation } from 'react-i18next'
import { Button, EmptyState, IconButton, LoadingLine } from '@/core/ui'
import { previewUrl, type Mark } from './api'
import { ToolIcon } from './ToolIcon'

export function MarksTab({
  marks,
  loading,
  current,
  isMarked,
  canWrite,
  onToggle,
  onJump,
  onRemove,
}: {
  marks: Mark[]
  loading: boolean
  current: { seriesId: string; index: number; count: number; label: string } | null
  isMarked: boolean
  canWrite: boolean
  onToggle: () => void
  onJump: (seriesId: string, index: number) => void
  onRemove: (mark: Mark) => void
}) {
  const { t } = useTranslation('imaging')
  return (
    <div className="stack img-tab">
      <div className="img-tab-head">
        <p className="small muted">
          {current ? t('marks.current', { index: current.index + 1, count: current.count, series: current.label }) : t('notes.anchorNone')}
        </p>
        {canWrite ? (
          <Button size="small" variant={isMarked ? 'default' : 'primary'} onClick={onToggle} disabled={!current} aria-pressed={isMarked}>
            <ToolIcon name={isMarked ? 'starFilled' : 'star'} />
            {isMarked ? t('marks.unmark') : t('marks.mark')} <kbd className="img-kbd">X</kbd>
          </Button>
        ) : null}
      </div>
      {loading ? <LoadingLine label={t('common:state.loading')} /> : null}
      {!loading && marks.length === 0 ? (
        <EmptyState compact icon="image" title={t('marks.empty')} text={canWrite ? t('marks.emptyHint') : undefined} />
      ) : null}
      {marks.length > 0 ? (
        <ul className="img-marks" aria-label={t('marks.title')}>
          {marks.map((mark) => {
            const here = current !== null && current.seriesId === mark.seriesId && current.index === mark.index
            return (
              <li key={mark.id} className="img-mark" aria-current={here ? 'true' : undefined}>
                <button type="button" className="img-mark-jump" onClick={() => onJump(mark.seriesId, mark.index)}>
                  <img className="img-mark-thumb" src={previewUrl(mark.seriesId, mark.index, null, 96)} alt="" loading="lazy" decoding="async" />
                  <span className="img-mark-info">
                    <strong>{mark.seriesLabel}</strong>
                    <span className="tiny muted img-tabular">{t('marks.slice', { index: mark.index + 1, count: mark.frameCount })}</span>
                    {mark.commentPreview ? (
                      <span className="tiny img-mark-preview">
                        {mark.commentPreview}
                        {mark.commentCount > 1 ? <span className="muted">{` (+${mark.commentCount - 1})`}</span> : null}
                      </span>
                    ) : (
                      <span className="tiny muted">{t('marks.noComment')}</span>
                    )}
                  </span>
                </button>
                {canWrite ? <IconButton icon="x" label={t('marks.remove')} onClick={() => onRemove(mark)} /> : null}
              </li>
            )
          })}
        </ul>
      ) : null}
    </div>
  )
}
