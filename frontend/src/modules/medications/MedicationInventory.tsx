import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { formatDate, formatNumber, todayIso } from '@/core/format'
import { Badge, Button, Icon, LoadingLine } from '@/core/ui'
import { formatExpiry } from './shared/format'
import { inventoryQuery, type PharmacyInventory } from './shared/inventory'

type Package = PharmacyInventory['items'][number]
const shownExpiry = (item: Package) =>
  formatExpiry(item.effectiveExpiry, item.expirySource === 'opened' ? 'day' : item.expiryPrecision)

export function MedicationInventory({ medicationId, canWrite }: { medicationId: string; canWrite: boolean }) {
  const { t } = useTranslation('medications')
  const inventory = useQuery(inventoryQuery(medicationId))
  const packages = inventory.data?.items ?? []
  const receipts = inventory.data?.receipts ?? []
  const nextExpiry = packages.find((item) => item.effectiveExpiry && item.expiryState !== 'expired')
  const amounts = new Map<string, number>()
  for (const item of packages) {
    const amount = item.remaining ?? item.quantity
    if (item.expiryState !== 'expired' && amount !== null) {
      amounts.set(item.unit, (amounts.get(item.unit) ?? 0) + amount)
    }
  }
  const hasUnknownAmounts = packages.some((item) =>
    item.expiryState !== 'expired' && item.remaining === null && item.quantity === null)
  const expiredCount = packages.filter((item) => item.expiryState === 'expired').length

  return (
    <section className="med-inventory stack" aria-label={t('inventory.title')}>
      <div className="row wrap med-inventory-head">
        <h4>{t('inventory.title')}</h4>
        {canWrite && (
          <Link className="btn small" to={`/pharmacy/scan?medication=${encodeURIComponent(medicationId)}`}>
            <Icon name="plus" /> {t('inventory.receive')}
          </Link>
        )}
      </div>
      {inventory.isPending && <LoadingLine label={t('common:state.loading')} />}
      {inventory.isError && (
        <div className="row wrap" role="status">
          <p className="small">{t('inventory.loadError')}</p>
          <Button size="small" onClick={() => void inventory.refetch()}>{t('inventory.retry')}</Button>
        </div>
      )}
      {inventory.data && packages.length === 0 && <p className="muted small">{t('inventory.empty')}</p>}
      {packages.length > 0 && (
        <>
          <div className="row wrap med-inventory-summary">
            <strong>{t('inventory.packageCount', { count: packages.length })}</strong>
            {[...amounts].map(([unit, amount]) => (
              <span className="num" key={unit}>{formatNumber(amount)} {unit}</span>
            ))}
            {nextExpiry && <span className="small">{t('inventory.nextExpiry', { date: shownExpiry(nextExpiry) })}</span>}
            {expiredCount > 0 && <Badge tone="danger">{t('inventory.expired', { count: expiredCount })}</Badge>}
          </div>
          {hasUnknownAmounts && <p className="muted small">{t('inventory.unknownAmounts')}</p>}
          <ul className="list-plain med-inventory-list">
            {packages.map((item, index) => {
              const amount = item.remaining ?? item.quantity
              return (
                <li key={item.id}>
                  <Link to={`/pharmacy?item=${encodeURIComponent(item.id)}`}>
                    {t('inventory.package', { position: index + 1, name: item.name })}
                  </Link>
                  <div className="row wrap muted small med-inventory-summary">
                    <span>{amount === null ? t('inventory.unknownAmount') : t('inventory.remaining', { amount: formatNumber(amount), unit: item.unit })}</span>
                    <span>{item.effectiveExpiry ? t('inventory.expiry', { date: shownExpiry(item) }) : t('inventory.unknownExpiry')}</span>
                    {item.batch && <span>{t('inventory.batch', { batch: item.batch })}</span>}
                  </div>
                </li>
              )
            })}
          </ul>
        </>
      )}
      {receipts.length > 0 && (
        <div>
          <h5>{t('inventory.receipts')}</h5>
          <ul className="list-plain med-inventory-list">
            {receipts.map((receipt) => (
              <li className="small" key={receipt.id}>
                {receipt.receivedOn === todayIso()
                  ? t('inventory.receivedToday', { count: receipt.packageCount })
                  : t('inventory.receivedOn', { count: receipt.packageCount, date: formatDate(receipt.receivedOn) })}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
