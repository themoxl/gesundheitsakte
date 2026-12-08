/**
 * Payload JSON schema helpers for the generic reviewer: local `$ref` resolution, nullable unions, field list in
 * display order (JSON pointers such as `/items/0/value`), immutable pointer updates and value search in word boxes.
 */

export type JsonSchema = Record<string, unknown>
export type FieldType = 'object' | 'array' | 'string' | 'number' | 'integer' | 'boolean' | 'unknown'

export interface FieldNode {
  pointer: string
  key: string
  label: string
  schema: JsonSchema
  type: FieldType
  required: boolean
  nullable: boolean
}

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

export function resolveRef(schema: unknown, root: JsonSchema, depth = 0): JsonSchema {
  if (!isObject(schema)) return {}
  const ref = schema.$ref
  if (typeof ref === 'string' && depth < 12) {
    const match = /^#\/(\$defs|definitions)\/(.+)$/.exec(ref)
    const defs = match ? (root[match[1]] as Record<string, unknown> | undefined) : undefined
    const target = match && defs ? defs[decodeToken(match[2])] : undefined
    const rest = Object.fromEntries(Object.entries(schema).filter(([k]) => k !== '$ref'))
    return { ...resolveRef(target, root, depth + 1), ...rest }
  }
  return schema
}

/** `anyOf/oneOf: [X, {type: null}]` -> X (nullable). Other unions: first branch. */
export function unwrap(schema: unknown, root: JsonSchema): { schema: JsonSchema; nullable: boolean } {
  let current = resolveRef(schema, root)
  let nullable = false
  for (let guard = 0; guard < 5; guard++) {
    const union = (current.anyOf ?? current.oneOf) as unknown[] | undefined
    if (Array.isArray(union)) {
      const branches = union.map((b) => resolveRef(b, root))
      const nonNull = branches.filter((b) => b.type !== 'null')
      nullable = nullable || nonNull.length < branches.length
      const { anyOf: _a, oneOf: _o, ...rest } = current
      current = { ...(nonNull[0] ?? {}), ...rest }
      continue
    }
    if (Array.isArray(current.type)) {
      const types = (current.type as string[]).filter((t) => t !== 'null')
      nullable = nullable || types.length < (current.type as string[]).length
      current = { ...current, type: types[0] ?? 'string' }
    }
    break
  }
  return { schema: current, nullable }
}

export function schemaType(schema: JsonSchema): FieldType {
  const type = schema.type
  if (type === 'object' || isObject(schema.properties)) return 'object'
  if (type === 'array') return 'array'
  if (type === 'string' || type === 'number' || type === 'integer' || type === 'boolean') return type
  if (Array.isArray(schema.enum)) return 'string'
  return 'unknown'
}

export function prettify(key: string): string {
  const words = key.replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[_-]+/g, ' ').trim()
  return words ? words[0].toUpperCase() + words.slice(1) : key
}

export function labelOf(schema: JsonSchema, key: string): string {
  return typeof schema.title === 'string' && schema.title ? schema.title : prettify(key)
}

export function encodeToken(token: string): string {
  return token.replace(/~/g, '~0').replace(/\//g, '~1')
}

export function decodeToken(token: string): string {
  return token.replace(/~1/g, '/').replace(/~0/g, '~')
}

export function childPointer(pointer: string, key: string | number): string {
  return `${pointer}/${encodeToken(String(key))}`
}

export function getAt(value: unknown, pointer: string): unknown {
  let node: unknown = value
  for (const raw of pointer.split('/').slice(1)) {
    const token = decodeToken(raw)
    if (Array.isArray(node)) node = node[Number(token)]
    else if (isObject(node)) node = node[token]
    else return undefined
  }
  return node
}

/** Immutable update; creates objects/arrays on the way. */
export function setAt<T>(value: T, pointer: string, next: unknown): T {
  const tokens = pointer.split('/').slice(1).map(decodeToken)
  const write = (node: unknown, index: number): unknown => {
    if (index === tokens.length) return next
    const token = tokens[index]
    const numeric = /^\d+$/.test(token)
    if (Array.isArray(node) || (node === undefined && numeric)) {
      const copy = Array.isArray(node) ? node.slice() : []
      copy[Number(token)] = write(copy[Number(token)], index + 1)
      return copy
    }
    const copy: Record<string, unknown> = isObject(node) ? { ...node } : {}
    copy[token] = write(copy[token], index + 1)
    return copy
  }
  return write(value, 0) as T
}

/** Leaf fields in display order (objects: property order, arrays: row by row). */
export function leafFields(root: JsonSchema, payload: unknown): FieldNode[] {
  const out: FieldNode[] = []
  const walk = (raw: unknown, value: unknown, pointer: string, key: string, required: boolean) => {
    const { schema, nullable } = unwrap(raw, root)
    const type = schemaType(schema)
    if (type === 'object') {
      const props = (schema.properties ?? {}) as Record<string, unknown>
      const requiredKeys = new Set((schema.required as string[] | undefined) ?? [])
      const data = isObject(value) ? value : {}
      for (const [name, sub] of Object.entries(props)) walk(sub, data[name], childPointer(pointer, name), name, requiredKeys.has(name))
      return
    }
    if (type === 'array') {
      const items = schema.items
      const { schema: itemSchema } = unwrap(items, root)
      const rows = Array.isArray(value) ? value : []
      rows.forEach((row, index) => {
        if (schemaType(itemSchema) === 'object' || schemaType(itemSchema) === 'array') walk(items, row, childPointer(pointer, index), key, false)
        else walk(items, row, childPointer(pointer, index), `${key}`, false)
      })
      return
    }
    out.push({ pointer, key, label: labelOf(schema, key), schema, type, required, nullable })
  }
  walk(root, payload, '', '', true)
  return out
}

/** Leaves of an arbitrary payload (custom reviewers without schema knowledge). */
export function payloadLeaves(value: unknown, pointer = ''): string[] {
  if (Array.isArray(value)) return value.flatMap((v, i) => payloadLeaves(v, childPointer(pointer, i)))
  if (isObject(value)) return Object.entries(value).flatMap(([k, v]) => payloadLeaves(v, childPointer(pointer, k)))
  return pointer ? [pointer] : []
}

/** Parse a number typed with decimal comma or point; `null` for empty, `undefined` for invalid. */
export function parseNumber(text: string, integer = false): number | null | undefined {
  const trimmed = text.trim().replace(/\s/g, '')
  if (!trimmed) return null
  let normalised = trimmed
  if (trimmed.includes(',') && trimmed.includes('.')) {
    normalised = trimmed.lastIndexOf(',') > trimmed.lastIndexOf('.') ? trimmed.replace(/\./g, '').replace(',', '.') : trimmed.replace(/,/g, '')
  } else if (trimmed.includes(',')) normalised = trimmed.replace(',', '.')
  if (!/^[-+]?\d*(?:\.\d+)?$/.test(normalised) || normalised === '' || normalised === '-' || normalised === '+') return undefined
  const value = Number(normalised)
  if (!Number.isFinite(value)) return undefined
  if (integer && !Number.isInteger(value)) return undefined
  return value
}

export function formatNumberInput(value: unknown, lang: string): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return value === null || value === undefined ? '' : String(value)
  const text = String(value)
  return lang === 'de' ? text.replace('.', ',') : text
}

// --- value search in word boxes (fallback highlight) ------------------------------------------
export interface WordBox {
  text: string
  x0: number
  y0: number
  x1: number
  y1: number
}

const norm = (text: string) => text.normalize('NFKC').toLowerCase().replace(/[‐‑‒–—−]/g, '-').trim()

export function valueVariants(value: unknown): string[] {
  if (value === null || value === undefined || typeof value === 'boolean') return []
  if (typeof value === 'number') {
    const text = String(value)
    return Array.from(new Set([text, text.replace('.', ','), Number.isInteger(value) ? `${text},0` : `${text.replace('.', ',')}0`]))
  }
  const text = String(value).trim()
  if (text.length < 2 && !/^\d$/.test(text)) return []
  const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text)
  if (iso) return [text, `${iso[3]}.${iso[2]}.${iso[1]}`, `${Number(iso[3])}.${Number(iso[2])}.${iso[1]}`]
  return [text]
}

/** First occurrence of ``value`` in the pages' word boxes: page and union box (normalised 0..1). */
export function findValueBox(
  pages: Array<{ pageNo: number; words: WordBox[] }>,
  value: unknown,
): { pageNo: number; bbox: [number, number, number, number] } | null {
  const variants = valueVariants(value).map(norm).filter(Boolean)
  for (const page of pages) {
    const words = page.words.map((w) => ({ ...w, n: norm(w.text) }))
    for (const variant of variants) {
      const tokens = variant.split(/\s+/)
      for (let i = 0; i < words.length; i++) {
        const hit: typeof words = []
        for (let j = 0; j < tokens.length && i + j < words.length; j++) {
          const word = words[i + j].n.replace(/[.,;:]+$/, '')
          if (word === tokens[j] || (tokens.length === 1 && boundedContains(words[i + j].n, tokens[j]))) hit.push(words[i + j])
          else break
        }
        if (hit.length === tokens.length) {
          return {
            pageNo: page.pageNo,
            bbox: [Math.min(...hit.map((w) => w.x0)), Math.min(...hit.map((w) => w.y0)), Math.max(...hit.map((w) => w.x1)), Math.max(...hit.map((w) => w.y1))],
          }
        }
      }
    }
  }
  return null
}

function boundedContains(word: string, token: string): boolean {
  const at = word.indexOf(token)
  if (at < 0) return false
  const before = word[at - 1] ?? ' '
  const after = word[at + token.length] ?? ' '
  const isDigit = (c: string) => /\d/.test(c)
  return !isDigit(before) && !isDigit(after) && !/[a-zäöüß]/i.test(before) && !(/[,.]/.test(after) && isDigit(word[at + token.length + 1] ?? ''))
}
