export type WorkbenchMapping =
  { type: 'url_param'; value: string } | { type: 'literal'; value: string | number | boolean }

export type WorkbenchChildConfig = {
  page: string
  title: string
  parameters: Record<string, WorkbenchMapping>
}

export type WorkbenchConfig = {
  form: WorkbenchChildConfig
  table: WorkbenchChildConfig & { show_actions: boolean }
  validation: {
    source: 'form_load'
    child: 'form'
    field: string
    matches_parent_parameter: string
    message: string
  }
  layout: {
    desktop: 'rows' | 'columns'
    form_width: 'narrow' | 'medium' | 'wide'
    section_style: 'card' | 'flat'
    form_content_width: 'contained' | 'full'
    show_section_headers: boolean
  }
}

export type WorkbenchConfigResult =
  | {
      ok: true
      config: WorkbenchConfig
      formParams: URLSearchParams
      tableParams: URLSearchParams
      validationExpectedValue: string
    }
  | { ok: false; message: string }

const PAGE_NAME_PATTERN = /^[A-Za-z0-9_.-]+$/

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === 'object' && !Array.isArray(value))
}

function readChild(
  value: unknown,
  kind: 'form' | 'table',
  parentParameterNames: Set<string>
): WorkbenchChildConfig | (WorkbenchChildConfig & { show_actions: boolean }) {
  if (!isRecord(value)) throw new Error(`Workbench ${kind} must be an object.`)

  const page = typeof value.page === 'string' ? value.page.trim() : ''
  if (!page || !PAGE_NAME_PATTERN.test(page)) {
    throw new Error(`Workbench ${kind} must reference a valid child page name.`)
  }

  const title = typeof value.title === 'string' ? value.title.trim() : ''
  if (!title) throw new Error(`Workbench ${kind} must have a section title.`)

  const rawMappings = value.parameters
  if (!isRecord(rawMappings)) throw new Error(`Workbench ${kind} parameter mappings must be an object.`)

  const parameters: Record<string, WorkbenchMapping> = {}
  Object.entries(rawMappings).forEach(([targetName, rawMapping]) => {
    if (!targetName.trim() || !isRecord(rawMapping)) {
      throw new Error(`Workbench ${kind} has a malformed parameter mapping.`)
    }

    const mappingType = rawMapping.type
    if (mappingType === 'url_param') {
      const sourceName = typeof rawMapping.value === 'string' ? rawMapping.value.trim() : ''
      if (!sourceName || !parentParameterNames.has(sourceName)) {
        throw new Error(
          `Workbench ${kind} mapping '${targetName}' references unknown parent parameter '${sourceName || '(empty)'}'.`
        )
      }
      parameters[targetName] = { type: 'url_param', value: sourceName }
      return
    }

    if (mappingType === 'literal') {
      const literal = rawMapping.value
      if (!['string', 'number', 'boolean'].includes(typeof literal)) {
        throw new Error(`Workbench ${kind} mapping '${targetName}' has an invalid literal value.`)
      }
      parameters[targetName] = { type: 'literal', value: literal as string | number | boolean }
      return
    }

    throw new Error(`Workbench ${kind} mapping '${targetName}' has unsupported type '${String(mappingType)}'.`)
  })

  const child = { page, title, parameters }
  return kind === 'table' ? { ...child, show_actions: value.show_actions !== false } : child
}

export function mapWorkbenchParams(
  mappings: Record<string, WorkbenchMapping>,
  parentParams: URLSearchParams
): URLSearchParams {
  const resolved = new URLSearchParams()
  Object.entries(mappings).forEach(([targetName, mapping]) => {
    const value = mapping.type === 'url_param' ? parentParams.get(mapping.value) : mapping.value
    if (value !== null && value !== undefined) resolved.set(targetName, String(value))
  })
  return resolved
}

export function resolveWorkbenchConfig(rawConfig: unknown, parentParams: URLSearchParams): WorkbenchConfigResult {
  try {
    if (!isRecord(rawConfig)) throw new Error('Workbench page configuration must be an object.')
    if (String(rawConfig.type || '').toLowerCase() !== 'workbench') {
      throw new Error("Workbench page configuration must use type 'workbench'.")
    }

    const rawParameters = isRecord(rawConfig.parameters) ? rawConfig.parameters : {}
    const parentParameterNames = new Set(Object.keys(rawParameters))
    const missing = Object.entries(rawParameters)
      .filter(([, definition]) => isRecord(definition) && definition.required === true)
      .map(([name]) => name)
      .filter(name => !parentParams.get(name)?.trim())
    if (missing.length) {
      throw new Error(
        `Missing required parameter${missing.length === 1 ? '' : 's'}: ${missing.join(', ')}. Open this workbench from its parent record.`
      )
    }

    if (!isRecord(rawConfig.workbench)) throw new Error("Workbench page configuration is missing 'workbench'.")
    const form = readChild(rawConfig.workbench.form, 'form', parentParameterNames) as WorkbenchChildConfig
    const table = readChild(rawConfig.workbench.table, 'table', parentParameterNames) as WorkbenchChildConfig & {
      show_actions: boolean
    }
    if (form.page === table.page) throw new Error('Workbench form and table must reference different child pages.')

    const rawValidation = rawConfig.workbench.validation
    if (Array.isArray(rawValidation))
      throw new Error('Workbench validation must be a single object. Remove the array around workbench.validation.')
    if (!isRecord(rawValidation)) throw new Error('Workbench must configure parent validation.')
    if (rawValidation.source !== 'form_load' || rawValidation.child !== 'form') {
      throw new Error("Workbench parent validation must use the form child's existing form_load contract.")
    }
    const validationField = typeof rawValidation.field === 'string' ? rawValidation.field.trim() : ''
    const validationParameter =
      typeof rawValidation.matches_parent_parameter === 'string' ? rawValidation.matches_parent_parameter.trim() : ''
    const validationMessage = typeof rawValidation.message === 'string' ? rawValidation.message.trim() : ''
    if (!validationField) throw new Error('Workbench parent validation must name a loaded form field.')
    if (!validationParameter || !parentParameterNames.has(validationParameter)) {
      throw new Error('Workbench parent validation must reference a declared parent parameter.')
    }
    if (!validationMessage) throw new Error('Workbench parent validation must have a user-facing message.')

    const rawLayoutValue = rawConfig.workbench.layout
    if (rawLayoutValue !== undefined && !isRecord(rawLayoutValue)) {
      throw new Error('Workbench layout must be an object.')
    }
    const rawLayout = isRecord(rawLayoutValue) ? rawLayoutValue : {}
    const rawDesktop = rawLayout.desktop ?? 'columns'
    const desktopAliases = {
      rows: 'rows',
      columns: 'columns',
      stack: 'rows',
      split: 'columns',
    } as const
    if (typeof rawDesktop !== 'string' || !(rawDesktop in desktopAliases)) {
      throw new Error("Workbench desktop layout must be 'rows' or 'columns'.")
    }
    const desktop = desktopAliases[rawDesktop as keyof typeof desktopAliases]
    const formWidth = ['narrow', 'medium', 'wide'].includes(String(rawLayout.form_width))
      ? (rawLayout.form_width as 'narrow' | 'medium' | 'wide')
      : 'medium'
    const rawSectionStyle = rawLayout.section_style ?? 'card'
    if (rawSectionStyle !== 'card' && rawSectionStyle !== 'flat') {
      throw new Error("Workbench section style must be 'card' or 'flat'.")
    }
    const rawFormContentWidth = rawLayout.form_content_width ?? 'contained'
    if (rawFormContentWidth !== 'contained' && rawFormContentWidth !== 'full') {
      throw new Error("Workbench form content width must be 'contained' or 'full'.")
    }
    const rawShowSectionHeaders = rawLayout.show_section_headers ?? true
    if (typeof rawShowSectionHeaders !== 'boolean') {
      throw new Error('Workbench show section headers setting must be a boolean.')
    }
    const config: WorkbenchConfig = {
      form,
      table,
      validation: {
        source: 'form_load',
        child: 'form',
        field: validationField,
        matches_parent_parameter: validationParameter,
        message: validationMessage,
      },
      layout: {
        desktop,
        form_width: formWidth,
        section_style: rawSectionStyle,
        form_content_width: rawFormContentWidth,
        show_section_headers: rawShowSectionHeaders,
      },
    }

    return {
      ok: true,
      config,
      formParams: mapWorkbenchParams(form.parameters, parentParams),
      tableParams: mapWorkbenchParams(table.parameters, parentParams),
      validationExpectedValue: parentParams.get(validationParameter) || '',
    }
  } catch (error) {
    return { ok: false, message: error instanceof Error ? error.message : 'Invalid workbench configuration.' }
  }
}
