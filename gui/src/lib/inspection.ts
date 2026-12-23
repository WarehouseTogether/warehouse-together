import { http } from './http'
export type Condition = { step: string; op: string; value: unknown } | { all: Condition[] } | { any: Condition[] }
export type InspectionStep = {
  step_code: string
  sequence: number
  step_type: 'QUESTION' | 'INFORMATION' | 'ACTION'
  label: string
  configuration: Record<string, any>
  run_when?: Condition | null
}
export type InspectionProfile = {
  id: string
  name: string
  description?: string
  active: boolean
  steps: InspectionStep[]
}
export type InspectionType = {
  id: string
  name: string
  active: boolean
  default_inspection_profile_id?: string | null
}
export type InspectionConfig = {
  profiles: InspectionProfile[]
  types: InspectionType[]
  locations: string[]
  assignments: { product_id: string; inspection_type_id: string; inspection_profile_id: string }[]
}
export type InspectionState = {
  inspection_required: boolean
  message?: string
  id: number
  context: string
  status: string
  revision: number
  outcome?: string
  subject: Record<string, any>
  profile: InspectionProfile
  current_step?: InspectionStep | null
  can_finish: boolean
  results: {
    step_code: string
    status: string
    result: Record<string, any>
    completed_at?: string
    completed_by?: number
    channel?: string
    last_error?: string
  }[]
}
export async function inspectionGet<T>(path: string) {
  return (await http.get<{ data: T }>(`/api/inspections${path}`)).data
}
export async function inspectionList<T>(path: string): Promise<T[]> {
  const rows: T[] = []
  for (let page = 1; ; page += 1) {
    const separator = path.includes('?') ? '&' : '?'
    const response = await http.get<{ data: T[]; meta: { page: { total_pages: number } } }>(
      `/api/inspections${path}${separator}page[number]=${page}&page[size]=500`
    )
    rows.push(...response.data)
    if (page >= response.meta.page.total_pages) return rows
  }
}
export async function inspectionPost<T>(path: string, body: unknown) {
  return (await http.post<{ data: T }>(`/api/inspections${path}`, body)).data
}
