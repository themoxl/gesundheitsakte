/** Notes UI for any entity. Owned by agent A; modules import only from here. */
export { NotesPanel, type NotesPanelProps } from './NotesPanel'
export { NoteEditor, type NoteEditorProps } from './NoteEditor'
export { NoteCard, type NoteCardProps } from './NoteCard'
export {
  anchorLabel,
  levelTone,
  MAX_TAG_LENGTH,
  MAX_TAGS,
  NOTE_LEVELS,
  notesKeys,
  parseTags,
  type NoteLevel,
  type NoteRead,
} from './model'
