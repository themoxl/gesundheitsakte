import { describe, expect, it } from 'vitest'
import { collectModules, defineModule, modules, navSections } from '@/core/registry'
import { buildResources } from '@/core/i18n'

describe('module registry', () => {
  it('ignores folders starting with an underscore (the template)', () => {
    const globbed = {
      '../../modules/_template/index.ts': { default: defineModule({ id: 'template' }) },
      '../../modules/labs/index.ts': { default: defineModule({ id: 'labs' }) },
      '../../modules/vitals/index.tsx': { default: defineModule({ id: 'vitals' }) },
    }
    expect(collectModules(globbed).map((m) => m.id)).toEqual(['labs', 'vitals'])
    expect(modules.map((m) => m.id)).not.toContain('template')
  })

  it('rejects duplicate module ids', () => {
    expect(() =>
      collectModules({
        '../../modules/a/index.ts': { default: defineModule({ id: 'x' }) },
        '../../modules/b/index.ts': { default: defineModule({ id: 'x' }) },
      }),
    ).toThrow(/duplicate/)
  })

  it('groups navigation in the fixed group order and filters admin items', () => {
    const list = [
      defineModule({ id: 'a', nav: [{ id: 'a', to: '/a', label: 'a', icon: 'flask', group: 'measurements', order: 2 }] }),
      defineModule({ id: 'b', nav: [{ id: 'b', to: '/b', label: 'b', icon: 'home', group: 'overview' }] }),
      defineModule({ id: 'c', nav: [{ id: 'c', to: '/c', label: 'c', icon: 'users', group: 'admin', adminOnly: true }] }),
    ]
    expect(navSections(list, false).map((s) => s.group)).toEqual(['overview', 'measurements'])
    expect(navSections(list, true).map((s) => s.group)).toEqual(['overview', 'measurements', 'admin'])
  })

  it('derives i18n namespaces from folder names and skips underscore folders', () => {
    const resources = buildResources({
      '../../modules/labs/i18n/de.json': { nav: { title: 'Labor' } },
      '../../modules/labs/i18n/en.json': { nav: { title: 'Labs' } },
      '../../modules/_template/i18n/de.json': { nav: { title: 'Vorlage' } },
      '../common/i18n/de.json': { ok: 'OK' },
    })
    expect(Object.keys(resources.de).sort()).toEqual(['common', 'labs'])
    expect(resources.en.labs).toEqual({ nav: { title: 'Labs' } })
  })
})
