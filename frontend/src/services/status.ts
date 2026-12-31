import type { SystemStatus } from '../types/status'

const apiBase = import.meta.env.VITE_API_BASE_URL.replace(/\/+$/, '')
export const statusUrl = new URL(apiBase + '/system/status', window.location.origin)
export const docsUrl = new URL('/docs', statusUrl)

function isStatus(value: unknown): value is SystemStatus {
  if (!value || typeof value !== 'object') return false
  const data = value as Partial<SystemStatus>
  return (
    typeof data.application === 'string' &&
    typeof data.version === 'string' &&
    typeof data.environment === 'string' &&
    (data.database?.status === 'connected' || data.database?.status === 'disconnected') &&
    data.ai?.provider === 'gemini' &&
    typeof data.ai.configured === 'boolean' &&
    data.ai.connectivity === 'not_checked'
  )
}

export async function fetchStatus(signal: AbortSignal): Promise<SystemStatus> {
  const response = await fetch(statusUrl, { signal, cache: 'no-store' })
  if (!response.ok) throw new Error('Status request failed')
  const data: unknown = await response.json()
  if (!isStatus(data)) throw new Error('Unexpected status response')
  return data
}
