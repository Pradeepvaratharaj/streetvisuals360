import type { ReactNode } from 'react'

export type IntelligenceDashboardTab = 'overview' | 'records' | 'evidence' | 'review'

const TAB_LABELS: Array<{ id: IntelligenceDashboardTab; label: string }> = [
  { id: 'overview', label: 'Overview' },
  { id: 'records', label: 'Records' },
  { id: 'evidence', label: 'Evidence' },
  { id: 'review', label: 'Review' },
]

export function DashboardFrame({
  eyebrow,
  title,
  scope,
  status,
  filters = [],
  onReset,
  children,
}: {
  eyebrow: string
  title: string
  scope: string
  status: 'ready' | 'loading' | 'error' | 'empty'
  filters?: string[]
  onReset?: () => void
  children: ReactNode
}) {
  return (
    <section className="pro-dashboard" aria-busy={status === 'loading'}>
      <header className="pro-dashboard__header">
        <div>
          <small>{eyebrow}</small>
          <h2>{title}</h2>
          <span>{scope}</span>
        </div>
        <div className="pro-dashboard__header-actions">
          <b className={`is-${status}`}>{status === 'ready' ? 'Saved intelligence' : status}</b>
          {onReset && <button onClick={onReset} type="button">Reset</button>}
        </div>
      </header>
      {filters.length > 0 && (
        <div className="pro-dashboard__filters" aria-label="Active dashboard filters">
          <span>Active filters</span>
          {filters.map((filter) => <b key={filter}>{filter}</b>)}
        </div>
      )}
      {children}
    </section>
  )
}

export function DashboardTabs({
  active,
  counts,
  onChange,
}: {
  active: IntelligenceDashboardTab
  counts?: Partial<Record<IntelligenceDashboardTab, number | null>>
  onChange: (tab: IntelligenceDashboardTab) => void
}) {
  return (
    <nav className="pro-dashboard__tabs" aria-label="Intelligence dashboard sections">
      {TAB_LABELS.map((tab) => (
        <button
          aria-current={active === tab.id ? 'page' : undefined}
          className={active === tab.id ? 'is-active' : ''}
          key={tab.id}
          onClick={() => onChange(tab.id)}
          type="button"
        >
          {tab.label}
          {counts?.[tab.id] != null && <b>{counts[tab.id]}</b>}
        </button>
      ))}
    </nav>
  )
}

function MetricIcon({ kind }: { kind: string }) {
  const paths: Record<string, ReactNode> = {
    streets: <><path d="M8 38 18 8h12l10 30M24 9v7m0 7v7m0 7v3" /></>,
    buildings: <><path d="M7 40V19l10-7 8 6 9-10 7 7v25M15 40V27h7v13m8 0V25h6v15" /></>,
    observations: <><circle cx="24" cy="24" r="15" /><path d="m17 24 5 5 10-11" /></>,
    confidence: <><path d="M8 38V25m8 13V18m8 20V11m8 27V21m8 17V15" /></>,
    review: <><path d="M12 8h24v32H12zM18 16h12M18 23h12M18 30h7" /><path d="m29 31 3 3 6-7" /></>,
    floors: <><path d="M10 41V8h28v33M10 18h28M10 28h28M17 13h4m6 0h4m-14 10h4m6 0h4m-14 10h4m6 0h4" /></>,
    assets: <><circle cx="12" cy="14" r="5" /><circle cx="36" cy="14" r="5" /><circle cx="24" cy="35" r="6" /><path d="m17 16 14 0M15 18l6 12m12-12-6 12" /></>,
    processing: <><path d="M10 12h28v24H10zM17 8v4m14-4v4M17 36v4m14-4v4M6 19h4m-4 10h4m28-10h4m-4 10h4" /><path d="m19 25 4 4 7-9" /></>,
  }
  return <svg aria-hidden="true" viewBox="0 0 48 48">{paths[kind] ?? paths.observations}</svg>
}

export function MetricCard({
  label,
  value,
  context,
  tone = 'emerald',
  icon = 'observations',
  progress,
  selected = false,
  title,
  onClick,
}: {
  label: string
  value: string | number
  context: string
  tone?: 'emerald' | 'blue' | 'violet' | 'cyan' | 'amber' | 'coral' | 'slate'
  icon?: string
  progress?: number | null
  selected?: boolean
  title?: string
  onClick?: () => void
}) {
  const Tag = onClick ? 'button' : 'div'
  return (
    <Tag
      className={`pro-metric pro-metric--${tone}${selected ? ' is-selected' : ''}`}
      onClick={onClick}
      title={title ?? `${label}: ${context}`}
      type={onClick ? 'button' : undefined}
    >
      <span className="pro-metric__icon"><MetricIcon kind={icon} /></span>
      <span className="pro-metric__copy"><small>{label}</small><strong>{value}</strong><em>{context}</em></span>
      {progress != null && <i><i style={{ width: `${Math.max(0, Math.min(100, progress))}%` }} /></i>}
    </Tag>
  )
}

export type DashboardSegment = {
  id: string
  label: string
  value: number
  color: string
}

export function DonutChart({
  title,
  subtitle,
  segments,
  selected,
  onSelect,
}: {
  title: string
  subtitle: string
  segments: DashboardSegment[]
  selected?: string | null
  onSelect?: (id: string) => void
}) {
  const total = segments.reduce((sum, item) => sum + item.value, 0)
  let cursor = 0
  const stops = segments.map((item) => {
    const start = cursor
    cursor += total ? item.value / total * 100 : 0
    return `${item.color} ${start}% ${cursor}%`
  }).join(', ')
  return (
    <section className="pro-chart-card">
      <header><div><strong>{title}</strong><span>{subtitle}</span></div><b>{total.toLocaleString()}</b></header>
      <div className="pro-donut-layout">
        <div className="pro-donut" role="img" aria-label={`${title}: ${total}`} style={{ background: total ? `conic-gradient(${stops})` : '#e5ebe8' }}>
          <div><strong>{total.toLocaleString()}</strong><span>total</span></div>
        </div>
        <div className="pro-donut-legend">
          {segments.map((item) => (
            <button className={selected === item.id ? 'is-active' : ''} key={item.id} onClick={() => onSelect?.(item.id)} type="button">
              <i style={{ background: item.color }} /><span>{item.label}</span><b>{item.value.toLocaleString()}</b>
              <small>{total ? `${Math.round(item.value / total * 100)}%` : '0%'}</small>
            </button>
          ))}
        </div>
      </div>
    </section>
  )
}

export function BarChart({
  title,
  subtitle,
  rows,
  selected,
  onSelect,
}: {
  title: string
  subtitle: string
  rows: DashboardSegment[]
  selected?: string | null
  onSelect?: (id: string) => void
}) {
  const maximum = Math.max(1, ...rows.map((row) => row.value))
  return (
    <section className="pro-chart-card">
      <header><div><strong>{title}</strong><span>{subtitle}</span></div></header>
      <div className="pro-bar-chart">
        {rows.map((row) => (
          <button className={selected === row.id ? 'is-active' : ''} key={row.id} onClick={() => onSelect?.(row.id)} type="button">
            <span title={row.label}>{row.label}</span>
            <i><i style={{ background: row.color, width: `${row.value / maximum * 100}%` }} /></i>
            <b>{row.value.toLocaleString()}</b>
          </button>
        ))}
      </div>
    </section>
  )
}

export function AIPerformancePanel({
  processed,
  total,
  failed,
  modelLabel,
}: {
  processed: number | null
  total: number | null
  failed: number | null
  modelLabel: string
}) {
  return (
    <details className="pro-ai-performance">
      <summary><span><MetricIcon kind="processing" /></span><div><strong>AI Performance &amp; Processing Insights</strong><small>Measured run data and explicitly unavailable metrics</small></div><b>Expand</b></summary>
      <div className="pro-ai-performance__grid">
        <div><span>Views processed</span><strong>{processed ?? 'Not available'}</strong><small>{processed == null ? 'No active run' : 'Measured'}</small></div>
        <div><span>Total viewpoints</span><strong>{total ?? 'Not available'}</strong><small>{total == null ? 'No active run' : 'Measured'}</small></div>
        <div><span>Failed / skipped</span><strong>{failed ?? 'Not available'}</strong><small>{failed == null ? 'No active run' : 'Measured'}</small></div>
        <div><span>Active model view</span><strong>{modelLabel}</strong><small>Configured filter</small></div>
        <div><span>Average latency</span><strong>Not available</strong><small>No aggregate telemetry connected</small></div>
        <div><span>Estimated cost</span><strong>Not available</strong><small>No validated cost ledger connected</small></div>
        <div><span>Validated accuracy</span><strong>Not available</strong><small>Requires labeled evaluation data</small></div>
        <div><span>Cost savings</span><strong>Not evaluated</strong><small>No all-VLM comparison baseline</small></div>
      </div>
    </details>
  )
}

export function DashboardState({
  kind,
  title,
  text,
}: {
  kind: 'loading' | 'empty' | 'error'
  title: string
  text: string
}) {
  return (
    <div className={`pro-dashboard-state is-${kind}`} role={kind === 'error' ? 'alert' : 'status'}>
      <span aria-hidden="true">{kind === 'loading' ? '' : kind === 'error' ? '!' : '◇'}</span>
      <div><strong>{title}</strong><p>{text}</p></div>
    </div>
  )
}
