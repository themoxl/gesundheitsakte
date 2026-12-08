import { sourceLabel, sourceUrl } from './links'
import type { TheaSource } from './types'

/** Source chip `[Q1]` - opens the measurement/document page when the app knows where it lives. */
export function TheaQuelle({ source, onOpen }: { source: TheaSource; onOpen?: (url: string) => void }) {
  const url = sourceUrl(source)
  const label = sourceLabel(source)
  const title = source.excerpt ? `„${source.excerpt}“` : (source.locator ?? undefined)
  if (url && onOpen) {
    return (
      <button type="button" className="thea-source" title={title} onClick={() => onOpen(url)}>
        {label}
      </button>
    )
  }
  return (
    <span className="thea-source" title={title}>
      {label}
    </span>
  )
}

export function TheaQuellen({ sources, onOpen }: { sources: TheaSource[]; onOpen?: (url: string) => void }) {
  if (!sources.length) return null
  return (
    <div className="thea-sources">
      {sources.map((source) => (
        <TheaQuelle key={`${source.id}-${source.ref.type}-${source.ref.id}`} source={source} onOpen={onOpen} />
      ))}
    </div>
  )
}
