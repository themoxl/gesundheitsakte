import { useTranslation } from 'react-i18next'
import type { CaptureReviewerProps } from '@/core/registry/types'
import { Badge, Field, Input } from '@/core/ui'

/**
 * Review component for captures of kind `template.entries` (backend TemplateCaptureSchema).
 * AI-extracted fields are dashed violet (`ki`) until the user confirms; Enter alone never confirms.
 */
export function TemplateReviewer({ payload, checks, onChange }: CaptureReviewerProps) {
  const { t } = useTranslation('template')
  const items = (payload.items as Array<{ title: string; entry_date: string }> | undefined) ?? []
  return (
    <div className="stack">
      {items.map((item, index) => {
        const failing = checks.filter((c) => c.item?.startsWith(`/items/${index}/`) && c.status !== 'ok')
        return (
          <div key={index} className="card">
            <Field label={t('fields.title')} ki>
              <Input
                value={item.title}
                onChange={(e) => {
                  const next = items.slice()
                  next[index] = { ...item, title: e.target.value }
                  onChange({ ...payload, items: next })
                }}
              />
            </Field>
            {failing.map((c) => (
              <Badge key={c.rule} tone={c.status === 'fail' ? 'danger' : 'warn'}>
                {c.message}
              </Badge>
            ))}
          </div>
        )
      })}
    </div>
  )
}
