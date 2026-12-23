import React, { useState } from 'react'
import { LogIn } from 'lucide-react'
import { SignInButton, SignInCard, SignInField } from '../components/SignInCard'
import { login } from '../lib/api'

type LoginProps = {
  onLoginSuccess: (user: any, password: string) => void
  logoUrl?: string | null
  passwordReset?: boolean
  isHandsetMode?: boolean
}

export default function Login({ onLoginSuccess, logoUrl, passwordReset, isHandsetMode }: LoginProps) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setLoading(true)
    setError(null)
    try {
      const res = await login({ email, password, remember })
      // If we are in handset mode, we want to ensure the URL reflects it after login
      if (isHandsetMode && window.location.pathname !== '/handset') {
        window.location.href = '/handset'
        return
      }
      onLoginSuccess(res.user, password)
    } catch (err: any) {
      setError(err.message || 'Invalid email or password')
    } finally {
      setLoading(false)
    }
  }

  return (
    <SignInCard logoUrl={logoUrl} error={error}>
      <form onSubmit={handleSubmit} className="space-y-5">
        <SignInField
          label="Email address"
          type="email"
          autoComplete="username"
          autoFocus
          value={email}
          onChange={setEmail}
          placeholder="name@company.com"
        />
        <SignInField
          label="Password"
          type="password"
          autoComplete="current-password"
          value={password}
          onChange={setPassword}
        />
        <div className="flex items-center justify-between px-1">
          <label className="flex items-center gap-2 cursor-pointer group">
            <div className="relative">
              <input
                type="checkbox"
                checked={remember}
                onChange={e => setRemember(e.target.checked)}
                className="sr-only peer"
              />
              <div className="h-5 w-5 rounded-md border border-slate-300 bg-white peer-checked:bg-indigo-600 peer-checked:border-indigo-600 transition-all" />
              <svg
                className="absolute top-1 left-1 h-3 w-3 text-white opacity-0 peer-checked:opacity-100 transition-opacity"
                fill="none"
                viewBox="0 0 24 24"
                stroke="currentColor"
                strokeWidth="4"
              >
                <path d="M5 13l4 4L19 7" />
              </svg>
            </div>
            <span className="text-sm text-slate-600 group-hover:text-slate-900 transition-colors">Remember me</span>
          </label>
          {passwordReset && (
            <a href="/reset" className="text-sm font-medium text-indigo-600 hover:text-indigo-500 transition-colors">
              Forgot password?
            </a>
          )}
        </div>
        {passwordReset === false && (
          <p className="px-1 text-sm text-slate-500">Forgot your password? Ask an administrator to reset it.</p>
        )}

        <SignInButton busy={loading}>
          <LogIn className="h-5 w-5" />
          <span>Sign in</span>
        </SignInButton>
      </form>
    </SignInCard>
  )
}
