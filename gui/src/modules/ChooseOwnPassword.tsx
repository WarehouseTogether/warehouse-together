import React, { useState } from 'react'
import { SignInButton, SignInCard, SignInField } from '../components/SignInCard'
import { changeOwnPassword } from '../lib/api'

type ChooseOwnPasswordProps = {
  email?: string | null
  logoUrl?: string | null
  /** The password just used to sign in; missing after a page reload, when it is asked for instead. */
  signInPassword?: string | null
  onDone: () => void | Promise<void>
}

/** Shown when someone signs in with a password that another person set for them. */
export default function ChooseOwnPassword({ email, logoUrl, signInPassword, onDone }: ChooseOwnPasswordProps) {
  const [temporary, setTemporary] = useState('')
  const [password, setPassword] = useState('')
  const [again, setAgain] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [saving, setSaving] = useState(false)

  const save = async (event: React.FormEvent) => {
    event.preventDefault()
    const current = signInPassword || temporary
    if (password.length < 8) return setError('Use at least 8 characters.')
    if (password === current) return setError('Choose a password that is different from the temporary one.')
    if (password !== again) return setError('The two passwords are not the same.')
    setSaving(true)
    setError(null)
    try {
      await changeOwnPassword({ current_password: current, new_password: password })
      await onDone()
    } catch (failure: any) {
      setError(failure?.message || 'Your password could not be saved. Try again.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <SignInCard
      logoUrl={logoUrl}
      title="Choose your own password"
      intro="The password you signed in with was temporary. Choose one that only you know."
      error={error}
    >
      <form onSubmit={save} className="space-y-5">
        {/* Lets a password manager save the new password against the right account. */}
        <input type="text" name="username" autoComplete="username" value={email || ''} readOnly hidden />
        {!signInPassword && (
          <SignInField
            label="Temporary password"
            type="password"
            autoComplete="current-password"
            autoFocus
            value={temporary}
            onChange={setTemporary}
          />
        )}
        <SignInField
          label="New password"
          type="password"
          autoComplete="new-password"
          help="At least 8 characters."
          autoFocus={Boolean(signInPassword)}
          value={password}
          onChange={setPassword}
        />
        <SignInField
          label="Type it again"
          type="password"
          autoComplete="new-password"
          value={again}
          onChange={setAgain}
        />
        <SignInButton busy={saving}>Save and continue</SignInButton>
      </form>
      <p className="mt-6 text-center text-sm text-slate-500">
        Signed in as {email}.{' '}
        <a href="/logout" className="font-medium text-indigo-600 hover:text-indigo-500">
          Sign out
        </a>
      </p>
    </SignInCard>
  )
}
