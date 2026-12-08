import { describe, expect, it } from 'vitest'
import { findValueBox, getAt, leafFields, parseNumber, payloadLeaves, setAt, unwrap } from './schema'

const schema = {
  type: 'object',
  properties: {
    items: { type: 'array', title: 'Einträge', items: { $ref: '#/$defs/Item' } },
    note: { anyOf: [{ type: 'string' }, { type: 'null' }], default: null },
  },
  $defs: {
    Item: {
      type: 'object',
      properties: {
        title: { type: 'string', title: 'Titel' },
        value: { anyOf: [{ type: 'number' }, { type: 'null' }], title: 'Wert' },
      },
      required: ['title'],
    },
  },
}

describe('capture schema helpers', () => {
  it('lists leaf fields in display order with pointers and labels', () => {
    const fields = leafFields(schema, { items: [{ title: 'A', value: 1 }, { title: 'B' }] })
    expect(fields.map((f) => f.pointer)).toEqual(['/items/0/title', '/items/0/value', '/items/1/title', '/items/1/value', '/note'])
    expect(fields[0].label).toBe('Titel')
    expect(fields[0].required).toBe(true)
    expect(fields[1].nullable).toBe(true)
    expect(fields[4].label).toBe('Note')
  })

  it('resolves nullable unions', () => {
    expect(unwrap({ anyOf: [{ type: 'string', format: 'date' }, { type: 'null' }] }, {})).toEqual({
      schema: { type: 'string', format: 'date' },
      nullable: true,
    })
  })

  it('updates pointers immutably and reads them back', () => {
    const payload = { items: [{ title: 'A' }] }
    const next = setAt(payload, '/items/0/value', 2.5)
    expect(getAt(next, '/items/0/value')).toBe(2.5)
    expect(getAt(payload, '/items/0/value')).toBeUndefined()
    expect(setAt({}, '/items/1/title', 'X')).toEqual({ items: [undefined, { title: 'X' }] })
    expect(payloadLeaves({ a: [{ b: 1 }], c: 'x' })).toEqual(['/a/0/b', '/c'])
  })

  it('parses numbers with decimal comma', () => {
    expect(parseNumber('5,9')).toBe(5.9)
    expect(parseNumber('1.234,5')).toBe(1234.5)
    expect(parseNumber('')).toBeNull()
    expect(parseNumber('abc')).toBeUndefined()
    expect(parseNumber('2,5', true)).toBeUndefined()
  })

  it('finds a value in word boxes (decimal comma and dates)', () => {
    const pages = [
      {
        pageNo: 2,
        words: [
          { text: 'Wert', x0: 0.1, y0: 0.5, x1: 0.15, y1: 0.52 },
          { text: '1,5', x0: 0.2, y0: 0.5, x1: 0.24, y1: 0.52 },
          { text: '12.03.2026', x0: 0.3, y0: 0.5, x1: 0.4, y1: 0.52 },
        ],
      },
    ]
    expect(findValueBox(pages, 1.5)).toEqual({ pageNo: 2, bbox: [0.2, 0.5, 0.24, 0.52] })
    expect(findValueBox(pages, '2026-03-12')?.bbox).toEqual([0.3, 0.5, 0.4, 0.52])
    expect(findValueBox(pages, 15)).toBeNull()
  })
})
