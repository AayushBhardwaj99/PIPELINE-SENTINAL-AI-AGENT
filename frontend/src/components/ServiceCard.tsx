import type { ReactNode } from 'react'

type State = 'Connected' | 'Disconnected' | 'Configured' | 'Not configured' | 'Unknown' | 'Checking'

interface Props {
  icon: ReactNode
  accent: 'blue' | 'cyan' | 'violet'
  title: string
  state: State
  children: ReactNode
}

const tones = {
  Connected: 'good',
  Disconnected: 'bad',
  Configured: 'info',
  'Not configured': 'warn',
  Unknown: 'muted',
  Checking: 'muted',
}

export function ServiceCard({ icon, accent, title, state, children }: Props) {
  return (
    <article className="service-card">
      <div className="flex items-center justify-between gap-2">
        <div aria-hidden="true" className={'service-icon ' + accent}>
          {icon}
        </div>
        <span className={'badge ' + tones[state]}>
          <span aria-hidden="true" />
          {state}
        </span>
      </div>
      <h3 className="mt-5 text-[18px] font-semibold tracking-[-0.025em]">{title}</h3>
      <p className="mt-1.5 text-sm leading-6 text-secondary">{children}</p>
    </article>
  )
}
