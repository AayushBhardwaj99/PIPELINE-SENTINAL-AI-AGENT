import {
  ArrowUpRight,
  BookOpen,
  Check,
  Clock3,
  CodeXml,
  Database,
  Layers3,
  LoaderCircle,
  RefreshCw,
  Server,
  TriangleAlert,
  Unplug,
} from 'lucide-react'
import { ServiceCard } from '../components/ServiceCard'
import { docsUrl, statusUrl } from '../services/status'
import type { StatusCheck } from '../types/status'
import network from '../assets/network.svg'

function summary(check: StatusCheck) {
  if (check.phase === 'loading') {
    return {
      title: 'Checking system status',
      detail: 'Waiting for a response from the API.',
      icon: LoaderCircle,
      tone: 'info',
    }
  }
  if (check.phase === 'error') {
    return { title: 'Backend disconnected', detail: check.message, icon: Unplug, tone: 'bad' }
  }
  if (check.data.database.status === 'disconnected') {
    return {
      title: 'Database unavailable',
      detail: 'The backend is online but cannot reach PostgreSQL.',
      icon: TriangleAlert,
      tone: 'warn',
    }
  }
  return {
    title: 'Core systems operational',
    detail: 'Backend API and PostgreSQL are connected.',
    icon: Check,
    tone: 'good',
  }
}

function GeminiMark() {
  return (
    <svg viewBox="0 0 24 24" width="26" height="26" fill="currentColor">
      <path d="M12 0C13.1 7.4 16.6 10.9 24 12 16.6 13.1 13.1 16.6 12 24 10.9 16.6 7.4 13.1 0 12 7.4 10.9 10.9 7.4 12 0Z" />
    </svg>
  )
}

export function StatusPage({ check, refresh }: { check: StatusCheck; refresh: () => void }) {
  const loading = check.phase === 'loading'
  const data = check.phase === 'success' ? check.data : undefined
  const connected = data?.database.status === 'connected'
  const unavailable = loading ? 'Checking' : 'Unknown'
  const { title, detail, icon: Icon, tone } = summary(check)
  return (
    <>
      <header className="topbar">
        <div className="wrapper flex h-full items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <img src="/sentinel.svg" alt="" className="w-8" />
            <span className="brand">{data?.application ?? 'Pipeline Sentinel'}</span>
            {data && <span className="version">v{data.version}</span>}
          </div>
          <nav aria-label="API information" className="flex items-center gap-5 text-sm">
            {data && (
              <span className="environment hidden items-center gap-2 capitalize sm:flex">
                <Layers3 size={16} aria-hidden="true" />
                {data.environment}
              </span>
            )}
            <a className="link" href={docsUrl.href} target="_blank" rel="noreferrer">
              <BookOpen size={16} aria-hidden="true" />
              API docs <ArrowUpRight size={15} aria-hidden="true" />
            </a>
          </nav>
        </div>
      </header>
      <main className="wrapper">
        <div className="heading flex items-center justify-between gap-3">
          <div>
            <h1>System status</h1>
            <p className="mt-2 text-[15px] tracking-[0.01em] text-secondary sm:text-base">
              Detect. Investigate. Resolve.
            </p>
          </div>
          <button
            className="refresh"
            onClick={refresh}
            disabled={loading}
            aria-label="Refresh system status"
          >
            <RefreshCw
              size={16}
              className={loading ? 'motion-safe:animate-spin' : ''}
              aria-hidden="true"
            />
            <span className="hidden min-[400px]:inline">Refresh</span>
          </button>
        </div>

        <section className="summary" role="status" aria-atomic="true">
          <img className="network" src={network} alt="" />
          <div className={'summary-icon ' + tone}>
            <Icon
              size={28}
              strokeWidth={2.6}
              className={loading ? 'motion-safe:animate-spin' : ''}
              aria-hidden="true"
            />
          </div>
          <div className="relative">
            <h2 className="text-xl font-semibold tracking-[-0.03em] sm:text-2xl">{title}</h2>
            <p className="mt-1.5 text-[14px] leading-6 text-secondary sm:text-[15px]">{detail}</p>
          </div>
        </section>

        <section aria-labelledby="services" aria-busy={loading} className="mt-9 sm:mt-11">
          <div className="mb-4 flex items-center justify-between gap-2">
            <h2 id="services" className="text-xl font-semibold tracking-[-0.025em]">
              Services
            </h2>
            <div className="flex items-center gap-2 text-xs text-secondary sm:text-[13px]">
              <Clock3 size={14} aria-hidden="true" />
              {loading ? (
                'Checking now…'
              ) : (
                <>
                  Last checked
                  <time dateTime={check.checkedAt.toISOString()} className="tabular-nums">
                    {check.checkedAt.toLocaleTimeString([], {
                      hour: '2-digit',
                      minute: '2-digit',
                      second: '2-digit',
                    })}
                  </time>
                </>
              )}
            </div>
          </div>
          <div className="grid gap-4 md:grid-cols-3 lg:gap-5">
            <ServiceCard
              title="Backend API"
              accent="blue"
              icon={<Server />}
              state={loading ? 'Checking' : data ? 'Connected' : 'Disconnected'}
            >
              {loading
                ? 'Contacting FastAPI…'
                : data
                  ? 'FastAPI is responding to requests.'
                  : 'Could not retrieve API status.'}
            </ServiceCard>
            <ServiceCard
              title="PostgreSQL"
              accent="cyan"
              icon={<Database />}
              state={!data ? unavailable : connected ? 'Connected' : 'Disconnected'}
            >
              {loading
                ? 'Awaiting backend status.'
                : !data
                  ? 'Database status unavailable.'
                  : connected
                    ? 'Database query succeeded.'
                    : 'Database connection failed.'}
            </ServiceCard>
            <ServiceCard
              title="Gemini AI"
              accent="violet"
              icon={<GeminiMark />}
              state={!data ? unavailable : data.ai.configured ? 'Configured' : 'Not configured'}
            >
              {!data ? 'Configuration unknown.' : 'Connectivity not verified.'}
            </ServiceCard>
          </div>
        </section>
        <footer className="mt-8 flex items-center justify-between gap-3 border-t border-line py-5 text-xs sm:text-[13px]">
          <div className="flex items-center gap-2.5 text-secondary">
            <CodeXml size={16} aria-hidden="true" />
            <code>GET {statusUrl.pathname}</code>
          </div>
          <a className="link" href={statusUrl.href} target="_blank" rel="noreferrer">
            View JSON <ArrowUpRight size={14} aria-hidden="true" />
          </a>
        </footer>
      </main>
    </>
  )
}
