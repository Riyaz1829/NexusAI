import { useQuery } from '@tanstack/react-query'
import { api } from './api'

export interface Limits { max_upload_mb: number; agent_max_steps: number; agent_step_timeout_seconds: number }

/** Server-side limits, so client-side validation matches what the backend will enforce. */
export function useLimits(): Limits {
  const q = useQuery({ queryKey: ['system-status'], queryFn: () => api<{ limits: Limits }>('/system/status'), staleTime: 300_000 })
  return q.data?.limits ?? { max_upload_mb: 20, agent_max_steps: 8, agent_step_timeout_seconds: 120 }
}
