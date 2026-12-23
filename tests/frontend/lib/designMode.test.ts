import { describe, expect, it } from 'vitest'

import type { CurrentUser } from '../../../gui/src/lib/api'
import { canUseDesignMode, DEFAULT_DESIGN_MODE, resolveDesignMode } from '../../../gui/src/lib/designMode'

const userWithRoles = (roles: string[]): CurrentUser => ({
  id: 1,
  email: 'operator@example.com',
  username: 'Operator',
  roles,
  default_page: null,
  handset_token: null,
  force_password_change: false,
})

describe('design mode authorization', () => {
  it('is off by default for every newly mounted application session', () => {
    expect(DEFAULT_DESIGN_MODE).toBe(false)
  })

  it('recognizes only the existing admin role', () => {
    expect(canUseDesignMode(userWithRoles(['user', 'admin']))).toBe(true)
    expect(canUseDesignMode(userWithRoles([' ADMIN ']))).toBe(true)
    expect(canUseDesignMode(userWithRoles(['configurator', 'supervisor']))).toBe(false)
    expect(canUseDesignMode(null)).toBe(false)
  })

  it('cannot be forced on for a non-admin request', () => {
    expect(resolveDesignMode(userWithRoles(['receiver']), true)).toBe(false)
    expect(resolveDesignMode(userWithRoles(['admin']), true)).toBe(true)
    expect(resolveDesignMode(userWithRoles(['admin']), false)).toBe(false)
  })
})
