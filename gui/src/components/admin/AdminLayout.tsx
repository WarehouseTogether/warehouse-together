import React, { type ReactNode } from 'react'
import { RefreshCw, Search } from 'lucide-react'

export function cls(...parts: Array<string | false | null | undefined>) {
  return parts.filter(Boolean).join(' ')
}

type AdminPageShellProps = {
  embedded?: boolean
  maxWidth?: string
  children: ReactNode
}

export function AdminPageShell({ embedded, maxWidth = 'max-w-7xl', children }: AdminPageShellProps) {
  const outerCls = embedded ? 'space-y-4' : 'h-full overflow-auto bg-slate-50'
  const innerCls = embedded ? 'space-y-4' : `mx-auto ${maxWidth} space-y-4 p-6`

  return (
    <div className={outerCls}>
      <div className={innerCls}>{children}</div>
    </div>
  )
}

type AdminHeaderProps = {
  title: string
  description?: ReactNode
  actions?: ReactNode
}

export function AdminHeader({ title, description, actions }: AdminHeaderProps) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <div className="sr-only">{title}</div>
        {description ? <p className="max-w-2xl text-sm text-slate-600">{description}</p> : null}
      </div>
      {actions ? <div className="ml-auto flex items-center gap-2">{actions}</div> : null}
    </div>
  )
}

type AdminSearchInputProps = {
  value: string
  onChange: (value: string) => void
  placeholder: string
  className?: string
  inputClassName?: string
}

export function AdminSearchInput({ value, onChange, placeholder, className, inputClassName }: AdminSearchInputProps) {
  return (
    <div className={cls('relative', className)}>
      <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
      <input
        className={cls('w-72 rounded border border-slate-300 py-2 pl-9 pr-3 text-sm', inputClassName)}
        value={value}
        onChange={event => onChange(event.target.value)}
        placeholder={placeholder}
      />
    </div>
  )
}

type AdminButtonProps = {
  children: ReactNode
  onClick?: () => void
  disabled?: boolean
  title?: string
  type?: 'button' | 'submit'
}

export function AdminPrimaryButton({ children, onClick, disabled, title, type = 'button' }: AdminButtonProps) {
  return (
    <button
      type={type}
      className="inline-flex items-center gap-2 rounded bg-indigo-600 px-3 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
      disabled={disabled}
      title={title}
      onClick={onClick}
    >
      {children}
    </button>
  )
}

export function AdminSecondaryButton({ children, onClick, disabled, title, type = 'button' }: AdminButtonProps) {
  return (
    <button
      type={type}
      className="inline-flex items-center gap-2 rounded border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
      disabled={disabled}
      title={title}
      onClick={onClick}
    >
      {children}
    </button>
  )
}

type AdminRefreshButtonProps = {
  onClick: () => void
  disabled?: boolean
  title?: string
}

export function AdminRefreshButton({ onClick, disabled, title = 'Refresh' }: AdminRefreshButtonProps) {
  return (
    <AdminIconButton title={title} onClick={onClick} disabled={disabled}>
      <RefreshCw className="h-5 w-5" />
    </AdminIconButton>
  )
}

type AdminSelectProps = {
  value: string
  onChange: (value: string) => void
  children: ReactNode
  className?: string
  title?: string
}

export function AdminSelect({ value, onChange, children, className, title }: AdminSelectProps) {
  return (
    <select
      value={value}
      onChange={event => onChange(event.target.value)}
      className={cls('rounded border border-slate-300 px-3 py-2 text-sm text-slate-700', className)}
      title={title}
    >
      {children}
    </select>
  )
}

type AdminTextInputProps = {
  value: string
  onChange: (value: string) => void
  placeholder?: string
  list?: string
  className?: string
}

export function AdminTextInput({ value, onChange, placeholder, list, className }: AdminTextInputProps) {
  return (
    <input
      type="text"
      value={value}
      onChange={event => onChange(event.target.value)}
      placeholder={placeholder}
      list={list}
      className={cls('w-48 rounded border border-slate-300 px-3 py-2 text-sm text-slate-700', className)}
    />
  )
}

type AdminIconButtonProps = AdminButtonProps & {
  variant?: 'default' | 'danger' | 'success'
}

export function AdminIconButton({
  children,
  onClick,
  disabled,
  title,
  type = 'button',
  variant = 'default',
}: AdminIconButtonProps) {
  const variantCls = {
    default: 'text-slate-500 hover:text-indigo-600 hover:bg-indigo-50',
    danger: 'text-slate-500 hover:text-red-600 hover:bg-red-50',
    success: 'text-slate-500 hover:text-green-700 hover:bg-green-50',
  }[variant]

  return (
    <button
      type={type}
      className={cls('rounded-lg p-1 transition-colors disabled:cursor-not-allowed disabled:opacity-50', variantCls)}
      disabled={disabled}
      title={title}
      onClick={onClick}
    >
      {children}
    </button>
  )
}

type AdminErrorBannerProps = {
  message: string | null
}

export function AdminErrorBanner({ message }: AdminErrorBannerProps) {
  if (!message) return null

  return <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{message}</div>
}

type AdminTableProps = {
  children: ReactNode
  className?: string
}

export function AdminTable({ children, className }: AdminTableProps) {
  return (
    <div className={cls('overflow-auto rounded border bg-white', className)}>
      <table className="min-w-full divide-y divide-slate-200">{children}</table>
    </div>
  )
}

type AdminTableHeadCellProps = {
  children: ReactNode
  align?: 'left' | 'right'
}

export function AdminTableHeadCell({ children, align = 'left' }: AdminTableHeadCellProps) {
  return (
    <th
      className={cls(
        'px-4 py-2 text-xs font-medium uppercase tracking-wide text-slate-500',
        align === 'right' ? 'text-right' : 'text-left'
      )}
    >
      {children}
    </th>
  )
}

type AdminTableStateRowProps = {
  colSpan: number
  children: ReactNode
}

export function AdminTableStateRow({ colSpan, children }: AdminTableStateRowProps) {
  return (
    <tr>
      <td colSpan={colSpan} className="px-4 py-10 text-center text-sm text-slate-500">
        {children}
      </td>
    </tr>
  )
}

type AdminTableCellProps = {
  children: ReactNode
  align?: 'left' | 'right'
  tone?: 'strong' | 'default' | 'muted'
  className?: string
  nowrap?: boolean
}

export function AdminTableCell({ children, align = 'left', tone = 'default', className, nowrap }: AdminTableCellProps) {
  const toneCls = {
    strong: 'text-slate-900',
    default: 'text-slate-600',
    muted: 'text-slate-500',
  }[tone]

  return (
    <td
      className={cls(
        'px-4 py-1.5 text-sm leading-5',
        toneCls,
        align === 'right' && 'text-right',
        nowrap && 'whitespace-nowrap',
        className
      )}
    >
      {children}
    </td>
  )
}

type AdminTableActionsProps = {
  children: ReactNode
}

export function AdminTableActions({ children }: AdminTableActionsProps) {
  return <div className="inline-flex items-center justify-end gap-1">{children}</div>
}

type AdminEmptyStateProps = {
  children: ReactNode
}

export function AdminEmptyState({ children }: AdminEmptyStateProps) {
  return <div className="rounded border bg-white p-4 text-sm text-slate-600">{children}</div>
}

type AdminStatusPillProps = {
  active: boolean
  activeLabel?: string
  inactiveLabel?: string
}

export function AdminStatusPill({ active, activeLabel = 'Active', inactiveLabel = 'Inactive' }: AdminStatusPillProps) {
  return (
    <span
      className={cls(
        'rounded-full px-2 py-0.5 text-xs font-medium',
        active ? 'bg-green-100 text-green-700' : 'bg-slate-100 text-slate-600'
      )}
    >
      {active ? activeLabel : inactiveLabel}
    </span>
  )
}

type AdminEditorHeaderProps = {
  backLabel: string
  onBack: () => void
  saveLabel?: string
  saving?: boolean
  onSave: () => void
}

export function AdminEditorHeader({ backLabel, onBack, saveLabel = 'Save', saving, onSave }: AdminEditorHeaderProps) {
  return (
    <div className="flex items-center justify-between">
      <button type="button" className="text-sm text-indigo-600 hover:underline" onClick={onBack}>
        {backLabel}
      </button>
      <button
        type="button"
        className="rounded bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
        disabled={saving}
        onClick={onSave}
      >
        {saving ? 'Saving...' : saveLabel}
      </button>
    </div>
  )
}

type AdminEditorGridProps = {
  children: ReactNode
}

export function AdminEditorGrid({ children }: AdminEditorGridProps) {
  return <div className="grid gap-4 lg:grid-cols-[1fr_360px]">{children}</div>
}

type AdminPanelProps = {
  children: ReactNode
  as?: 'section' | 'aside' | 'div'
  className?: string
}

export function AdminPanel({ children, as: Component = 'div', className }: AdminPanelProps) {
  return <Component className={cls('rounded border bg-white p-4', className)}>{children}</Component>
}
