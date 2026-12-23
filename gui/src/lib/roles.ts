const BUILTIN_ROLE_LABELS: Record<string, string> = {
  admin: 'Admin',
  superuser: 'Superuser',
  shift_manager: 'Shift Manager',
  operative: 'Operative',
  stock_control: 'Stock Control',
}

/** Present friendly group labels without changing the names used for permissions. */
export const roleDisplayName = (name: string): string =>
  Object.prototype.hasOwnProperty.call(BUILTIN_ROLE_LABELS, name) ? BUILTIN_ROLE_LABELS[name] : name
