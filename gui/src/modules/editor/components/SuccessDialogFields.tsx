import type { ActionSuccessConfig } from '../../../lib/api'

type SuccessDialogFieldsProps = {
  id: string
  success?: ActionSuccessConfig
  onChange: (updates: Partial<ActionSuccessConfig>) => void
}

/** Button editor controls for on_success.message_mode "dialog" and on_success.copy. */
export default function SuccessDialogFields({ id, success, onChange }: SuccessDialogFieldsProps) {
  const isDialog = success?.message_mode === 'dialog'
  return (
    <div className="space-y-1">
      <div className="flex items-center gap-2">
        <input
          id={id}
          type="checkbox"
          className="h-4 w-4"
          checked={isDialog}
          onChange={e =>
            onChange(
              e.target.checked
                ? { message_mode: 'dialog' }
                : { message_mode: undefined, copy: undefined, acknowledge: undefined }
            )
          }
        />
        <label htmlFor={id} className="text-sm">
          Show the message in a dialog with a Copy button
        </label>
      </div>
      {isDialog && (
        <div>
          <label htmlFor={`${id}_copy`} className="block text-[11px] text-slate-500 mb-1">
            Copy (optional; defaults to the whole message)
          </label>
          <input
            id={`${id}_copy`}
            className="border rounded px-2 py-1 w-full"
            value={success?.copy || ''}
            onChange={e => onChange({ copy: e.target.value || undefined })}
            placeholder="{result.raw_key}"
          />
          <label htmlFor={`${id}_acknowledge`} className="block text-[11px] text-slate-500 mb-1 mt-2">
            Tick box needed to close (optional)
          </label>
          <input
            id={`${id}_acknowledge`}
            className="border rounded px-2 py-1 w-full"
            value={success?.acknowledge || ''}
            onChange={e => onChange({ acknowledge: e.target.value || undefined })}
            placeholder="I have stored this key"
          />
        </div>
      )}
      <div className="text-[11px] text-slate-500">
        Messages can use {'{result.key}'}, {'{form.field}'}, {'{row.column}'} and {'{params.name}'}.
      </div>
    </div>
  )
}
