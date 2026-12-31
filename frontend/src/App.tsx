import { useEffect, useState } from 'react'
import { StatusPage } from './pages/StatusPage'
import { fetchStatus } from './services/status'
import type { StatusCheck } from './types/status'

export default function App() {
  const [request, setRequest] = useState(0)
  const [check, setCheck] = useState<StatusCheck>({ phase: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    const timeout = window.setTimeout(() => controller.abort('timeout'), 10000)
    fetchStatus(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setCheck({ phase: 'success', data, checkedAt: new Date() })
      })
      .catch(() => {
        const timedOut = controller.signal.reason === 'timeout'
        if (controller.signal.aborted && !timedOut) return
        setCheck({
          phase: 'error',
          checkedAt: new Date(),
          message: timedOut
            ? 'Status request timed out. Check the API and try again.'
            : 'Check that FastAPI is running and the API URL is correct.',
        })
      })
      .finally(() => window.clearTimeout(timeout))
    return () => {
      window.clearTimeout(timeout)
      controller.abort()
    }
  }, [request])

  function refresh() {
    setCheck({ phase: 'loading' })
    setRequest((number) => number + 1)
  }

  return <StatusPage check={check} refresh={refresh} />
}
