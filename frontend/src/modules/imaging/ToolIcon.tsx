/** Viewer tool icons (stroke icons like `@/core/ui` Icon, paths from DICOM-Viewer). Module-local on purpose. */
import type { JSX } from 'react'

const PATHS = {
  stack: <path d="M4 5h16v4H4zM4 12h16M4 16h16M4 20h16" />,
  hand: (
    <path d="M8 12V6a1.5 1.5 0 0 1 3 0v5-7a1.5 1.5 0 0 1 3 0v7-5a1.5 1.5 0 0 1 3 0v6-3a1.5 1.5 0 0 1 3 0v6c0 4-2.5 6-6 6h-1c-2.5 0-4-1-5.5-3l-4-5c-1-1.6 1-3.1 2.2-2z" />
  ),
  zoom: (
    <>
      <circle cx="10" cy="10" r="6.5" />
      <path d="m15 15 6 6M7.5 10h5M10 7.5v5" />
    </>
  ),
  window: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <path d="M12 3.5a8.5 8.5 0 0 1 0 17z" fill="currentColor" stroke="none" />
    </>
  ),
  pin: (
    <>
      <path d="M18 9c0 4-6 11-6 11S6 13 6 9a6 6 0 1 1 12 0z" />
      <circle cx="12" cy="9" r="1.8" />
    </>
  ),
  reset: <path d="M4 10a8 8 0 1 1 1 7M4 5v5h5" />,
  minus: <path d="M5 12h14" />,
  plus: <path d="M5 12h14M12 5v14" />,
  left: <path d="m14 5-7 7 7 7" />,
  right: <path d="m10 5 7 7-7 7" />,
  basket: <path d="M4 9h16l-1.5 10h-13zM8 9l4-5 4 5M10 13v3m4-3v3" />,
  star: <path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z" />,
  starFilled: <path d="m12 3.5 2.6 5.3 5.9.9-4.3 4.1 1 5.8L12 16.9l-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z" fill="currentColor" />,
  comment: <path d="M4.5 5h15v10.5H10L5.5 19.5v-4h-1z" />,
  list: <path d="M9 6.5h11M9 12h11M9 17.5h11M4.5 6.5h.01M4.5 12h.01M4.5 17.5h.01" />,
  grid: <path d="M4.5 4.5h6.5V11H4.5zM13 4.5h6.5V11H13zM4.5 13h6.5v6.5H4.5zM13 13h6.5v6.5H13z" />,
  crosshair: (
    <>
      <circle cx="12" cy="12" r="6.5" />
      <path d="M12 2.5v5M12 16.5v5M2.5 12h5M16.5 12h5" />
    </>
  ),
  sparkle: <path d="M12 3.5 13.8 10l6.7 2-6.7 2L12 20.5 10.2 14l-6.7-2 6.7-2zM19 3.5v3M17.5 5h3" />,
  chevron: <path d="m6 9 6 6 6-6" />,
} satisfies Record<string, JSX.Element>

export type ToolIconName = keyof typeof PATHS

export function ToolIcon({ name }: { name: ToolIconName }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      className="icon"
    >
      {PATHS[name]}
    </svg>
  )
}
