import { http } from './http'
import type { HandsetInputRequest } from '../hooks/useHandsetSocket'

export type HandsetSession = {
  id: string
  user_id: number
  username: string
  status: string
  connected: boolean
  title: string
  created_at: number
  updated_at: number
  seq: number
  current_request: HandsetInputRequest | null
  process: { name: string; script: string; code_version: string } | null
  debug_until: number
  recovery_error: string | null
  recording_error: string | null
  recording_dropped: number
  unknown_operations: Record<string, unknown>[]
  work?: {
    equipment_ids: string[]
    tasks: { id: number; reference: string | null; container_id: string | null; equipment_id: string | null }[]
    possibly_truncated: boolean
  }
}
export type SessionEvent = {
  seq: number
  at: number
  kind: string
  level: string
  run_id: string | null
  action_id: string | null
  data: Record<string, any>
}
export type SessionDetail = { session: HandsetSession; events: SessionEvent[]; has_older: boolean }
export type SessionList = { sessions: HandsetSession[]; recording_error: string | null; recording_dropped: number }
export type SessionAction = 'reset' | 'end' | 'debug_on' | 'debug_off'

export const listHandsetSessions = (search: string) =>
  http.get<SessionList>(`/handset/sessions?search=${encodeURIComponent(search)}`)
export const getHandsetSession = (id: string, before?: number) =>
  http.get<SessionDetail>(`/handset/sessions/${encodeURIComponent(id)}${before ? `?before=${before}` : ''}`)
export const controlHandsetSession = (id: string, action: SessionAction, commandId: string, outcomeReview?: string) =>
  http.post<{ session: HandsetSession }>(`/handset/sessions/${encodeURIComponent(id)}`, {
    action,
    command_id: commandId,
    outcome_review: outcomeReview,
  })
