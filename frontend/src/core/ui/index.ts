/**
 * Core UI primitives (docs/design.md §7). Shared and frozen during the parallel phase: modules that need
 * something generic build it inside their own folder (prefixed CSS classes, e.g. `lab-`).
 */
export { Badge, PersonBadge, personColorVar, StatusChip, type Tone } from './Badge'
export { Button, IconButton, TextButton, type ButtonProps } from './Button'
export { cx } from './cx'
export { Dialog } from './Dialog'
export { EmptyState, LoadingLine } from './EmptyState'
export { FileDrop } from './FileDrop'
export { Checkbox, DateInput, Field, Input, Select, Textarea, type SelectOption } from './form'
export { Icon, ICON_NAMES, type IconName } from './Icon'
export { Card, KeyValue, Panel } from './Panel'
export { Popover } from './Popover'
export { Table, type Column } from './Table'
export { Tabs, type TabItem } from './Tabs'
export { ToastProvider, useToast } from './Toast'
