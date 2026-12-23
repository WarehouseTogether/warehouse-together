import type React from 'react'

export type CodeLanguage = 'sql' | 'json' | 'python' | 'text'

type SqlEditorProps = {
  value: string
  onChange: (sql: string) => void
  placeholder?: string
  /** Defaults to SQL, the editor's original use. Only the label and placeholder depend on it. */
  language?: CodeLanguage
  /** Visible lines; without it the editor keeps its original fixed height. */
  rows?: number
  id?: string
  name?: string
  readOnly?: boolean
  className?: string
  'aria-label'?: string
  'aria-required'?: boolean
  'aria-invalid'?: boolean
  'aria-describedby'?: string
}

const LANGUAGE_LABELS: Record<CodeLanguage, string> = { sql: 'SQL', json: 'JSON', python: 'Python', text: 'Text' }

export default function SqlEditor({
  value,
  onChange,
  placeholder,
  language = 'sql',
  rows,
  id,
  name,
  readOnly,
  className,
  ...aria
}: SqlEditorProps) {
  const defaultPlaceholder =
    language === 'sql' ? 'SELECT column1, column2 FROM table WHERE condition = :param' : undefined
  return (
    <textarea
      id={id}
      name={name}
      className={className ?? `border rounded w-full ${rows ? '' : 'h-56 '}p-2 font-mono text-sm`}
      aria-label={aria['aria-label'] ?? (id ? undefined : LANGUAGE_LABELS[language] || 'SQL')}
      aria-required={aria['aria-required']}
      aria-invalid={aria['aria-invalid']}
      aria-describedby={aria['aria-describedby']}
      data-language={language}
      value={value}
      rows={rows}
      readOnly={readOnly}
      spellCheck={false}
      onChange={(event: React.ChangeEvent<HTMLTextAreaElement>) => onChange(event.target.value)}
      placeholder={placeholder || defaultPlaceholder}
    />
  )
}
