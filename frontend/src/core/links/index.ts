/**
 * Links UI for any entity (stable public API for modules and the integration step):
 *
 *   import { LinkedItems } from '@/core/links'
 *   <LinkedItems type="condition" id={c.id} canWrite={person?.canWrite ?? false} personId={c.personId} />
 *
 * `LinkDialog` opens the "Verknüpfen" dialog on its own; `linksKeys` are the React Query keys
 * (`['links', type, id]`) to invalidate after creating links in module code (`create_link` on the server).
 */
export { LinkedItems, type LinkedItemsProps } from './LinkedItems'
export { LinkDialog, type LinkDialogProps } from './LinkDialog'
export { createLink, deleteLink, linksKeys, RELATIONS, useLinkedItems, type LinkedItem, type EntityKey } from './api'
