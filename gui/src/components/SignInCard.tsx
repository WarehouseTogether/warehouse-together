import React, { useId, useState } from 'react'
import { AlertCircle, Loader2 } from 'lucide-react'

const INPUT_CLASS =
  'w-full px-4 py-3 rounded-2xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/20 focus:border-indigo-500 transition-all'

type SignInCardProps = {
  logoUrl?: string | null
  title?: string
  intro?: React.ReactNode
  error?: string | null
  children: React.ReactNode
}

/** The card shared by every screen a person meets before they reach the menu. */
export function SignInCard({ logoUrl, title, intro, error, children }: SignInCardProps) {
  const [failedLogo, setFailedLogo] = useState<string | null>(null)
  return (
    <main className="min-h-screen flex items-center justify-center bg-slate-50 p-4 font-sans">
      <div className="w-full max-w-md rounded-3xl border border-slate-100 bg-white p-8 shadow-xl">
        <div className="flex h-12 items-center justify-center mb-8">
          {logoUrl && logoUrl !== failedLogo ? (
            <img
              src={logoUrl}
              alt="Warehouse Together"
              className="max-h-12 max-w-[12rem] object-contain"
              onError={() => setFailedLogo(logoUrl)}
            />
          ) : (
            <span className="text-xl font-semibold text-slate-800">Warehouse Together</span>
          )}
        </div>
        {title && <h1 className="text-center text-xl font-semibold text-slate-900">{title}</h1>}
        {intro && <p className="mt-2 mb-6 text-center text-sm leading-6 text-slate-600">{intro}</p>}
        {error && (
          <div
            role="alert"
            className="mb-6 p-4 bg-red-50 border border-red-100 rounded-2xl flex items-start gap-3 text-red-800 text-sm"
          >
            <AlertCircle className="h-5 w-5 flex-shrink-0" />
            <span>{error}</span>
          </div>
        )}
        {children}
      </div>
    </main>
  )
}

type SignInFieldProps = Omit<React.InputHTMLAttributes<HTMLInputElement>, 'onChange'> & {
  label: string
  help?: string
  onChange: (value: string) => void
}

export function SignInField({ label, help, onChange, type, ...input }: SignInFieldProps) {
  const id = useId()
  const [shown, setShown] = useState(false)
  const isPassword = type === 'password'
  return (
    <div>
      <label htmlFor={id} className="block text-sm font-medium text-slate-700 mb-1.5 ml-1">
        {label}
      </label>
      <div className="relative">
        <input
          {...input}
          id={id}
          type={isPassword && shown ? 'text' : type}
          required
          aria-describedby={help ? `${id}-help` : undefined}
          onChange={event => onChange(event.target.value)}
          className={isPassword ? `${INPUT_CLASS} pr-16` : INPUT_CLASS}
        />
        {isPassword && (
          <button
            type="button"
            onClick={() => setShown(!shown)}
            aria-label={`${shown ? 'Hide' : 'Show'} ${label.toLowerCase()}`}
            className="absolute inset-y-0 right-0 px-4 text-sm font-medium text-slate-500 hover:text-slate-800"
          >
            {shown ? 'Hide' : 'Show'}
          </button>
        )}
      </div>
      {help && (
        <p id={`${id}-help`} className="mt-1.5 ml-1 text-sm text-slate-500">
          {help}
        </p>
      )}
    </div>
  )
}

export function SignInButton({ busy, children }: { busy: boolean; children: React.ReactNode }) {
  return (
    <button
      type="submit"
      disabled={busy}
      className="w-full bg-indigo-600 hover:bg-indigo-700 text-white font-semibold py-3.5 rounded-2xl shadow-lg shadow-indigo-200 transition-all flex items-center justify-center gap-2 disabled:opacity-70 disabled:cursor-not-allowed"
    >
      {busy ? <Loader2 className="h-5 w-5 animate-spin" aria-label="Please wait" /> : children}
    </button>
  )
}
