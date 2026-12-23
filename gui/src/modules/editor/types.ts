import type { ConditionalBehavior } from '../../lib/pageConditions'
import type { ButtonActionConfig } from '../../lib/api'
import type { FormElementLayout } from '../../lib/formLayout'

export type FormField = ConditionalBehavior & {
  type: string
  name?: string
  label?: string
  _id?: string
  placeholder?: string
  accept?: string
  required?: boolean
  readOnly?: boolean
  minlength?: number
  maxlength?: number
  min?: number | string
  max?: number | string
  pattern?: string
  layout?: FormElementLayout
  options?: Array<{ value: string; label: string }>
  lookup_source?: string
  lookup_params?: Record<string, string>
  // model_select specifics
  model_select_limit?: number
  // select / model_select: the value is an array of option values
  multiple?: boolean
  // code field specifics
  language?: 'sql' | 'json' | 'python' | 'text'
  rows?: number
  // a short explanation shown under the field
  help?: string
  // image specifics: the field holding the image URL
  source_field?: string
  media_field?: string
  // load_sql auto-populate
  autoPopulateColumn?: string
  // button specifics
  id?: string
  button_label?: string
  action?: ButtonActionConfig
  // alert specifics
  text?: string
  alertType?: 'info' | 'success' | 'warning' | 'danger'
}

export type FieldPaletteItem = {
  type: FormField['type']
  label: string
}

export const FIELD_PALETTE: FieldPaletteItem[] = [
  { type: 'header', label: 'Header' },
  { type: 'alert', label: 'Alert' },
  { type: 'text', label: 'Text' },
  { type: 'password', label: 'Password' },
  { type: 'number', label: 'Number' },
  { type: 'date', label: 'Date' },
  { type: 'textarea', label: 'Textarea' },
  { type: 'code', label: 'Code' },
  { type: 'image', label: 'Image preview' },
  { type: 'label_preview', label: 'Label preview' },
  { type: 'select', label: 'Select' },
  { type: 'model_select', label: 'Model Select' },
  { type: 'radio', label: 'Radio' },
  { type: 'checkbox', label: 'Checkbox' },
  { type: 'autocomplete', label: 'Autocomplete' },
  { type: 'guid', label: 'GUID' },
  { type: 'autogen_id', label: 'Auto-generated ID' },
  { type: 'file', label: 'File upload' },
  { type: 'button', label: 'Button' },
]

export type ChangeEntry = {
  path: string
  type: 'added' | 'removed' | 'changed'
  before?: any
  after?: any
}
