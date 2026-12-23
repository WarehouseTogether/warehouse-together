import type { CurrentUser } from './api'

export const DEFAULT_DESIGN_MODE = false

export function canUseDesignMode(user: CurrentUser | null | undefined): boolean {
  return Boolean(user?.roles.some(role => role.trim().toLowerCase() === 'admin'))
}

export function resolveDesignMode(user: CurrentUser | null | undefined, requested: boolean): boolean {
  return requested && canUseDesignMode(user)
}
