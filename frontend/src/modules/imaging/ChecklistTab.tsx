/**
 * "Checkliste": questions for the review with an answer each (offen / ja / nein / unklar + free text), a builder
 * (add, remove, reorder) and templates (built-in neutral default, save the list as template, apply, JSON import/
 * export). The questions help to look at the images and prepare the talk with the doctor - they judge nothing.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Button, EmptyState, Field, IconButton, Input, LoadingLine, Select, Textarea, useToast } from '@/core/ui'
import {
  answerChecklistItem,
  CHECKLIST_ANSWERS,
  createTemplate,
  deleteTemplate,
  imagingError,
  imagingKeys,
  listTemplates,
  putChecklist,
  type ChecklistAnswer,
  type ChecklistItem,
  type ChecklistQuestion,
  type ChecklistTemplate,
} from './api'
import { downloadJson, parseTemplateFile, safeFileName, templateFile } from './review'

export type ChecklistMode = 'answer' | 'build'

/** Apply a template to a question list: "replace" keeps ids (and answers) of questions with the same text. */
export function applyTemplate(current: ChecklistQuestion[], template: ChecklistQuestion[], mode: 'replace' | 'append'): ChecklistQuestion[] {
  const key = (q: ChecklistQuestion) => q.question.trim().toLocaleLowerCase()
  const byText = new Map(current.map((q) => [key(q), q]))
  if (mode === 'append') {
    return [...current, ...template.filter((q) => !byText.has(key(q))).map((q) => ({ id: null, question: q.question, hint: q.hint ?? '' }))]
  }
  return template.map((q) => ({ id: byText.get(key(q))?.id ?? null, question: q.question, hint: q.hint ?? '' }))
}

function AnswerItem({ item, number, canWrite, studyId }: { item: ChecklistItem; number: number; canWrite: boolean; studyId: string }) {
  const { t } = useTranslation('imaging')
  const queryClient = useQueryClient()
  const notify = useToast()
  const [note, setNote] = useState(item.note)
  const [noteOpen, setNoteOpen] = useState(false)
  const refs = useRef<Array<HTMLButtonElement | null>>([])
  useEffect(() => setNote(item.note), [item.note])
  const save = useMutation({
    mutationFn: (body: { answer?: ChecklistAnswer; note?: string }) => answerChecklistItem(item.id, body),
    onSuccess: async (updated) => {
      queryClient.setQueryData<{ items: ChecklistItem[]; total: number }>(imagingKeys.checklist(studyId), (current) =>
        current ? { ...current, items: current.items.map((i) => (i.id === updated.id ? updated : i)) } : current,
      )
      await queryClient.invalidateQueries({ queryKey: imagingKeys.review(studyId) })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })
  const onKey = (event: KeyboardEvent<HTMLButtonElement>, position: number) => {
    const delta = event.key === 'ArrowRight' || event.key === 'ArrowDown' ? 1 : event.key === 'ArrowLeft' || event.key === 'ArrowUp' ? -1 : 0
    if (!delta) return
    event.preventDefault()
    event.stopPropagation()
    const next = (position + delta + CHECKLIST_ANSWERS.length) % CHECKLIST_ANSWERS.length
    refs.current[next]?.focus()
    if (canWrite) save.mutate({ answer: CHECKLIST_ANSWERS[next] })
  }
  const labelId = `img-q-${item.id}`
  return (
    <li className="img-question" data-answer={item.answer}>
      <div className="img-question-head">
        <span className="img-question-number num">{String(number).padStart(2, '0')}</span>
        <div className="img-question-text">
          <strong id={labelId}>{item.question}</strong>
          {item.hint ? <span className="small muted">{item.hint}</span> : null}
        </div>
      </div>
      <div className="seg img-answers" role="radiogroup" aria-labelledby={labelId}>
        {CHECKLIST_ANSWERS.map((answer, position) => (
          <button
            key={answer}
            ref={(el) => {
              refs.current[position] = el
            }}
            type="button"
            role="radio"
            aria-checked={item.answer === answer}
            aria-pressed={item.answer === answer}
            tabIndex={item.answer === answer ? 0 : -1}
            disabled={!canWrite || save.isPending}
            onClick={() => item.answer !== answer && save.mutate({ answer })}
            onKeyDown={(e) => onKey(e, position)}
          >
            {t(`checklist.answers.${answer}`)}
          </button>
        ))}
      </div>
      {canWrite && !noteOpen && !item.note && !note ? (
        <div className="img-question-note">
          <button type="button" className="text-btn small" onClick={() => setNoteOpen(true)}>
            {t('checklist.addNote')}
          </button>
        </div>
      ) : canWrite ? (
        <div className="img-question-note">
          <Field label={t('checklist.note')}>
            <Textarea
              rows={2}
              value={note}
              maxLength={20000}
              autoFocus={noteOpen && !item.note}
              onChange={(e) => setNote(e.target.value)}
              placeholder={t('checklist.notePlaceholder')}
            />
          </Field>
          {note.trim() !== item.note ? (
            <Button size="small" onClick={() => save.mutate({ note })} busy={save.isPending}>
              {t('checklist.saveNote')}
            </Button>
          ) : null}
        </div>
      ) : item.note ? (
        <p className="img-question-answer small">{item.note}</p>
      ) : null}
    </li>
  )
}

function Builder({
  studyId,
  personId,
  items,
  draft,
  onDraft,
  onDone,
}: {
  studyId: string
  personId: string
  items: ChecklistItem[]
  draft: ChecklistQuestion[]
  onDraft: (draft: ChecklistQuestion[] | null) => void
  onDone: () => void
}) {
  const { t } = useTranslation('imaging')
  const queryClient = useQueryClient()
  const notify = useToast()
  const templates = useQuery({ queryKey: imagingKeys.templates(personId), queryFn: () => listTemplates(personId) })
  const [templateId, setTemplateId] = useState('default')
  const [name, setName] = useState('')
  const fileRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLOListElement>(null)
  const all: ChecklistTemplate[] = templates.data?.items ?? []
  const selected = all.find((tpl) => tpl.id === templateId) ?? all[0] ?? null
  const answered = new Set(items.filter((i) => i.answer !== 'open' || i.note).map((i) => i.id))
  const keptIds = new Set(draft.map((q) => q.id).filter(Boolean))
  const losing = [...answered].filter((id) => !keptIds.has(id)).length

  const refreshTemplates = () => queryClient.invalidateQueries({ queryKey: imagingKeys.templates(personId) })
  const save = useMutation({
    mutationFn: () => putChecklist(studyId, draft.filter((q) => q.question.trim()).map((q) => ({ ...q, question: q.question.trim(), hint: (q.hint ?? '').trim() }))),
    onSuccess: async (data) => {
      queryClient.setQueryData(imagingKeys.checklist(studyId), data)
      await queryClient.invalidateQueries({ queryKey: imagingKeys.review(studyId) })
      await queryClient.invalidateQueries({ queryKey: ['thea'] })
      onDraft(null)
      onDone()
      notify(t('checklist.applied'))
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })
  const saveTemplate = useMutation({
    mutationFn: () =>
      createTemplate({
        personId,
        name: name.trim(),
        questions: draft.filter((q) => q.question.trim()).map((q) => ({ question: q.question.trim(), hint: (q.hint ?? '').trim() })),
      }),
    onSuccess: async (template) => {
      setName('')
      await refreshTemplates()
      setTemplateId(template.id)
      notify(t('checklist.templateSaved', { name: template.name }))
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })
  const importTemplate = useMutation({
    mutationFn: async (file: File) => {
      const parsed = parseTemplateFile(await file.text())
      if (!parsed) throw new Error('invalid_template_file')
      return createTemplate({ personId, name: parsed.name || file.name.replace(/\.json$/i, '').slice(0, 200) || t('checklist.importedName'), questions: parsed.questions })
    },
    onSuccess: async (template) => {
      await refreshTemplates()
      setTemplateId(template.id)
      notify(t('checklist.templateImported', { name: template.name, count: template.questions.length }))
    },
    onError: (error) =>
      notify(error instanceof Error && error.message === 'invalid_template_file' ? t('checklist.invalidFile') : imagingError(error, t), { tone: 'error' }),
  })
  const removeTemplate = useMutation({
    mutationFn: (id: string) => deleteTemplate(id),
    onSuccess: async () => {
      setTemplateId('default')
      await refreshTemplates()
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })

  const patch = (index: number, value: Partial<ChecklistQuestion>) => onDraft(draft.map((q, i) => (i === index ? { ...q, ...value } : q)))
  const move = (index: number, delta: number) => {
    const next = [...draft]
    const [item] = next.splice(index, 1)
    next.splice(index + delta, 0, item)
    onDraft(next)
  }
  const add = () => {
    onDraft([...draft, { id: null, question: '', hint: '' }])
    window.setTimeout(() => listRef.current?.querySelector<HTMLInputElement>('li:last-child input')?.focus(), 0)
  }
  const emptyQuestions = draft.some((q) => !q.question.trim())

  return (
    <div className="stack">
      <section className="img-builder-templates" aria-label={t('checklist.templates')}>
        <h3>{t('checklist.templates')}</h3>
        {templates.isPending ? <LoadingLine label={t('common:state.loading')} /> : null}
        <div className="img-inline-form">
          <Select
            aria-label={t('checklist.template')}
            value={selected?.id ?? ''}
            onChange={(e) => setTemplateId(e.target.value)}
            options={all.map((tpl) => ({ value: tpl.id, label: `${tpl.name} (${tpl.questions.length})${tpl.builtin ? ` · ${t('checklist.builtin')}` : ''}` }))}
          />
        </div>
        <div className="row img-wrap-row">
          <Button size="small" disabled={!selected} onClick={() => selected && onDraft(applyTemplate(draft, selected.questions, 'replace'))}>
            {t('checklist.useTemplate')}
          </Button>
          <Button size="small" variant="ghost" disabled={!selected} onClick={() => selected && onDraft(applyTemplate(draft, selected.questions, 'append'))}>
            {t('checklist.appendTemplate')}
          </Button>
          <Button
            size="small"
            variant="ghost"
            icon="download"
            disabled={!selected}
            onClick={() => selected && downloadJson(`checkliste-${safeFileName(selected.name)}.json`, templateFile(selected.name, selected.questions))}
          >
            {t('checklist.exportTemplate')}
          </Button>
          <Button size="small" variant="ghost" icon="upload" onClick={() => fileRef.current?.click()} busy={importTemplate.isPending}>
            {t('checklist.importTemplate')}
          </Button>
          {selected && !selected.builtin ? (
            <Button size="small" variant="ghost" icon="trash" onClick={() => removeTemplate.mutate(selected.id)} busy={removeTemplate.isPending}>
              {t('checklist.deleteTemplate')}
            </Button>
          ) : null}
          <input
            ref={fileRef}
            type="file"
            accept="application/json,.json"
            hidden
            data-testid="template-file"
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) importTemplate.mutate(file)
              e.target.value = ''
            }}
          />
        </div>
        <form
          className="img-inline-form"
          onSubmit={(e) => {
            e.preventDefault()
            if (name.trim() && draft.some((q) => q.question.trim())) saveTemplate.mutate()
          }}
        >
          <Input aria-label={t('checklist.templateName')} placeholder={t('checklist.templateName')} value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
          <Button type="submit" size="small" disabled={!name.trim() || !draft.some((q) => q.question.trim())} busy={saveTemplate.isPending}>
            {t('checklist.saveTemplate')}
          </Button>
        </form>
      </section>
      <section aria-label={t('checklist.yourList')}>
        <div className="row">
          <h3>
            {t('checklist.yourList')} <span className="muted num">{draft.length}</span>
          </h3>
          <span className="spacer" />
          <Button size="small" icon="plus" onClick={add}>
            {t('checklist.addQuestion')}
          </Button>
        </div>
        {draft.length === 0 ? <p className="muted small">{t('checklist.emptyDraft')}</p> : null}
        <ol className="img-builder" ref={listRef}>
          {draft.map((question, index) => (
            <li key={question.id ?? `new-${index}`} className="img-builder-item">
              <span className="img-question-number num" aria-hidden="true">
                {String(index + 1).padStart(2, '0')}
              </span>
              <div className="img-builder-fields">
                <Input
                  aria-label={t('checklist.questionLabel', { number: index + 1 })}
                  value={question.question}
                  maxLength={500}
                  placeholder={t('checklist.questionPlaceholder')}
                  onChange={(e) => patch(index, { question: e.target.value })}
                />
                <Input
                  aria-label={t('checklist.hintLabel', { number: index + 1 })}
                  className="img-builder-hint"
                  value={question.hint ?? ''}
                  maxLength={4000}
                  placeholder={t('checklist.hintPlaceholder')}
                  onChange={(e) => patch(index, { hint: e.target.value })}
                />
              </div>
              <div className="img-builder-actions">
                <IconButton icon="chevron-down" className="img-up" label={t('checklist.moveUp', { number: index + 1 })} disabled={index === 0} onClick={() => move(index, -1)} />
                <IconButton icon="chevron-down" label={t('checklist.moveDown', { number: index + 1 })} disabled={index === draft.length - 1} onClick={() => move(index, 1)} />
                <IconButton icon="trash" label={t('checklist.removeQuestion', { number: index + 1 })} onClick={() => onDraft(draft.filter((_, i) => i !== index))} />
              </div>
            </li>
          ))}
        </ol>
      </section>
      <div className="img-builder-foot stack">
        <p className="muted tiny">{t('checklist.applyHint')}</p>
        {losing ? <p className="note-strip warning small">{t('checklist.losing', { count: losing })}</p> : null}
        {emptyQuestions ? <p className="muted tiny">{t('checklist.emptyIgnored')}</p> : null}
        <div className="row">
          <Button variant="primary" onClick={() => save.mutate()} busy={save.isPending}>
            {t('checklist.apply')}
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              onDraft(null)
              onDone()
            }}
          >
            {t('checklist.discard')}
          </Button>
        </div>
      </div>
    </div>
  )
}

export function ChecklistTab({
  studyId,
  personId,
  canWrite,
  items,
  loading,
  mode,
  onMode,
  draft,
  onDraft,
}: {
  studyId: string
  personId: string | null
  canWrite: boolean
  items: ChecklistItem[]
  loading: boolean
  mode: ChecklistMode
  onMode: (mode: ChecklistMode) => void
  draft: ChecklistQuestion[] | null
  onDraft: (draft: ChecklistQuestion[] | null) => void
}) {
  const { t } = useTranslation('imaging')
  const queryClient = useQueryClient()
  const notify = useToast()
  const templates = useQuery({
    queryKey: imagingKeys.templates(personId ?? ''),
    queryFn: () => listTemplates(personId!),
    enabled: canWrite && personId !== null && items.length === 0,
  })
  const startDefault = useMutation({
    mutationFn: () => {
      const template = templates.data?.items.find((tpl) => tpl.builtin) ?? templates.data?.items[0]
      return putChecklist(studyId, (template?.questions ?? []).map((q) => ({ question: q.question, hint: q.hint ?? '' })))
    },
    onSuccess: async (data) => {
      queryClient.setQueryData(imagingKeys.checklist(studyId), data)
      await queryClient.invalidateQueries({ queryKey: imagingKeys.review(studyId) })
    },
    onError: (error) => notify(imagingError(error, t), { tone: 'error' }),
  })
  const answered = items.filter((i) => i.answer !== 'open').length
  const building = canWrite && mode === 'build' && personId !== null

  const enterBuilder = () => {
    onDraft(draft ?? items.map((i) => ({ id: i.id, question: i.question, hint: i.hint })))
    onMode('build')
  }

  return (
    <div className="stack img-tab">
      {canWrite ? (
        <div className="seg img-checklist-modes" role="group" aria-label={t('checklist.modes')}>
          <button type="button" aria-pressed={!building} onClick={() => onMode('answer')}>
            {t('checklist.answerMode')}
          </button>
          <button type="button" aria-pressed={building} onClick={enterBuilder}>
            {t('checklist.buildMode')}
          </button>
        </div>
      ) : null}
      {loading ? <LoadingLine label={t('common:state.loading')} /> : null}
      {building && draft ? (
        <Builder studyId={studyId} personId={personId} items={items} draft={draft} onDraft={onDraft} onDone={() => onMode('answer')} />
      ) : (
        <>
          <p className="small muted">{t('checklist.intro')}</p>
          {items.length > 0 ? (
            <div className="img-progress-line">
              <progress max={items.length} value={answered} aria-label={t('checklist.progressLabel')} />
              <span className="small num">{t('checklist.progress', { answered, total: items.length })}</span>
            </div>
          ) : null}
          {!loading && items.length === 0 ? (
            <EmptyState
              compact
              icon="clipboard"
              title={t('checklist.empty')}
              text={canWrite ? t('checklist.emptyHint') : undefined}
              action={
                canWrite ? (
                  <Button size="small" variant="primary" onClick={() => startDefault.mutate()} busy={startDefault.isPending} disabled={!templates.data}>
                    {t('checklist.startDefault')}
                  </Button>
                ) : undefined
              }
            />
          ) : null}
          {items.length > 0 ? (
            <ol className="img-questions" aria-label={t('checklist.title')}>
              {items.map((item, index) => (
                <AnswerItem key={item.id} item={item} number={index + 1} canWrite={canWrite} studyId={studyId} />
              ))}
            </ol>
          ) : null}
        </>
      )}
    </div>
  )
}
