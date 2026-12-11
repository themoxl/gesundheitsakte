/** Quick capture tiles (phone PWA, docs/design.md §3): tiles come from modules' `quickCapture`. */
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'
import { Page } from '@/core/layout/Portals'
import { useActivePerson } from '@/core/persons/PersonProvider'
import { allQuickCapture, type QuickCaptureTile } from '@/core/registry'
import { useTheaContext } from '@/core/thea'
import { EmptyState, Icon, LoadingLine, PersonBadge } from '@/core/ui'

const noSubtitle = (): string | null => null

/** One tile; `tile.useSubtitle` (optional hook of the module) adds a second line such as the last value. */
function Tile({ tile, personId, onOpen }: { tile: QuickCaptureTile; personId: string | null; onOpen: () => void }) {
  const { t } = useTranslation('home')
  const useSubtitle = tile.useSubtitle ?? noSubtitle
  const subtitle = useSubtitle(personId)
  return (
    <button type="button" className="tile" onClick={onOpen}>
      <Icon name={tile.icon} />
      <span>
        {t(tile.label)}
        {subtitle ? (
          <small>
            <br />
            {subtitle}
          </small>
        ) : (
          tile.description && (
            <small>
              <br />
              {t(tile.description)}
            </small>
          )
        )}
      </span>
    </button>
  )
}

export default function QuickCapturePage() {
  const { t } = useTranslation('home')
  const navigate = useNavigate()
  const { person, loading } = useActivePerson()
  const [sheet, setSheet] = useState<QuickCaptureTile | null>(null)
  const tiles = allQuickCapture()
  useTheaContext({ module: 'home', screen: 'quick-entry', personId: person?.id ?? null, viewText: t('quick.title') })

  return (
    <Page title={t('quick.title')} actions={person ? <PersonBadge name={person.displayName} color={person.color} /> : null}>
      {loading ? <LoadingLine label={t('common:state.loading')} /> : !person ? (
        <EmptyState icon="users" title={t('noPerson.title')} text={t('noPerson.text')} action={<Link className="btn primary" to="/persons">{t('noPerson.action')}</Link>} />
      ) : tiles.length === 0 ? (
        <EmptyState icon="plus" title={t('quick.empty')} />
      ) : (
        <div className="tiles">
          {tiles.map((tile) => (
            <Tile
              key={tile.id}
              tile={tile}
              personId={person?.id ?? null}
              onOpen={() => (tile.sheet ? setSheet(tile) : tile.to && navigate(tile.to))}
            />
          ))}
        </div>
      )}
      {sheet?.sheet && person && <sheet.sheet personId={person.id} onClose={() => setSheet(null)} />}
    </Page>
  )
}
