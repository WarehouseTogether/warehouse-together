import React, { useEffect, useState } from 'react'
import { AlertCircle } from 'lucide-react'
import { Modal } from '../components/core/Modal'
import { changeOwnPassword } from '../lib/api'

type ChangePasswordModalProps = {
  isOpen: boolean
  userLabel?: string | null
  onClose: () => void
  onPasswordChanged: () => void | Promise<void>
}

export default function ChangePasswordModal({
  isOpen,
  userLabel,
  onClose,
  onPasswordChanged,
}: ChangePasswordModalProps) {
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  useEffect(() => {
    if (!isOpen) {
      setCurrentPassword('')
      setNewPassword('')
      setConfirmPassword('')
      setError(null)
    }
  }, [isOpen])

  const save = async (event: React.FormEvent) => {
    event.preventDefault()
    if (!currentPassword) {
      setError('Enter your current password.')
      return
    }
    if (newPassword.length < 8) {
      setError('New password must be at least 8 characters.')
      return
    }
    if (newPassword !== confirmPassword) {
      setError('New passwords do not match.')
      return
    }

    try {
      setSaving(true)
      setError(null)
      await changeOwnPassword({
        current_password: currentPassword,
        new_password: newPassword,
      })
      await onPasswordChanged()
    } catch (changeError: any) {
      setError(changeError?.message || 'Failed to change password')
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      maxWidth="max-w-lg"
      title="Change Password"
      subtitle={userLabel || undefined}
      footer={
        <>
          <button type="button" onClick={onClose} className="px-4 py-2 font-medium text-slate-600 hover:text-slate-800">
            Cancel
          </button>
          <button
            type="submit"
            form="change-password"
            disabled={saving}
            className="rounded-xl bg-indigo-600 px-6 py-2 font-bold text-white shadow-md hover:bg-indigo-700 disabled:opacity-50"
          >
            {saving ? 'Saving…' : 'Change Password'}
          </button>
        </>
      }
    >
      <form id="change-password" noValidate onSubmit={save} className="space-y-4">
        {error ? (
          <div className="flex items-start gap-3 rounded-xl border border-red-100 bg-red-50 p-3 text-sm text-red-800">
            <AlertCircle className="mt-0.5 h-5 w-5 flex-shrink-0" />
            <span>{error}</span>
          </div>
        ) : null}
        <PasswordField
          label="Current Password"
          value={currentPassword}
          autoComplete="current-password"
          onChange={setCurrentPassword}
        />
        <PasswordField label="New Password" value={newPassword} autoComplete="new-password" onChange={setNewPassword} />
        <PasswordField
          label="Confirm New Password"
          value={confirmPassword}
          autoComplete="new-password"
          onChange={setConfirmPassword}
        />
      </form>
    </Modal>
  )
}

function PasswordField({
  label,
  value,
  autoComplete,
  onChange,
}: {
  label: string
  value: string
  autoComplete: string
  onChange: (value: string) => void
}) {
  return (
    <label className="block space-y-1.5">
      <span className="px-1 text-xs font-bold uppercase text-slate-500">{label}</span>
      <input
        type="password"
        required
        value={value}
        autoComplete={autoComplete}
        onChange={event => onChange(event.target.value)}
        className="w-full rounded-xl border border-slate-200 px-4 py-2 outline-none transition-all focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
      />
    </label>
  )
}
