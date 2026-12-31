export interface SystemStatus {
  application: string
  version: string
  environment: string
  database: { status: 'connected' | 'disconnected' }
  ai: {
    provider: 'gemini'
    configured: boolean
    connectivity: 'not_checked'
  }
}

export type StatusCheck =
  | { phase: 'loading' }
  | { phase: 'success'; checkedAt: Date; data: SystemStatus }
  | { phase: 'error'; checkedAt: Date; message: string }
