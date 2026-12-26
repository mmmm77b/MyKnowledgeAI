import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { History, RefreshCw } from 'lucide-react'
import { apiGet } from '../../api/client'
import { Badge, Button, Skeleton } from '../../components/ui'
import { formatDateTime } from '../../lib/utils'
import { ROLE_LABELS, formatDuration, runStatusLabel, type AgentRun, type AgentStats } from './types'

const STATUS_OPTIONS = [
  ['', '全部状态'],
  ['ok', '成功'],
  ['error', '失败'],
  ['max_steps', '步数用尽'],
  ['pending_approval', '待审批'],
]
const ROLE_OPTIONS = [
  ['', '全部角色'],
  ...Object.entries(ROLE_LABELS),
]

export function RunHistory({
  onOpen,
  onContinue,
}: {
  onOpen: (runId: number) => void
  onContinue: (run: AgentRun) => void
}) {
  const qc = useQueryClient()
  const [status, setStatus] = useState('')
  const [role, setRole] = useState('')

  const statsQuery = useQuery({
    queryKey: ['agent-stats'],
    queryFn: () => apiGet<AgentStats>('/agent/runs/stats'),
  })

  const runsQuery = useQuery({
    queryKey: ['agent-runs', status, role],
    queryFn: () => {
      const params = new URLSearchParams({ limit: '20', offset: '0' })
      if (status) params.set('status', status)
      if (role) params.set('role', role)
      return apiGet<{ total: number; runs: AgentRun[] }>(`/agent/runs?${params.toString()}`)
    },
  })

  async function refresh() {
    await qc.invalidateQueries({ queryKey: ['agent-runs'] })
    await qc.invalidateQueries({ queryKey: ['agent-stats'] })
  }

  const stats = statsQuery.data
  const runs = runsQuery.data?.runs ?? []

  return (
    <section className="rounded-2xl border border-line bg-surface p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-ink"><History className="h-4 w-4 text-accent" />运行历史</div>
        <Button variant="ghost" size="icon" title="刷新运行历史" aria-label="刷新运行历史" onClick={() => void refresh()}>
          <RefreshCw className="h-3.5 w-3.5" />
        </Button>
      </div>

      {stats && (
        <div className="mt-2 flex flex-wrap gap-1.5 text-[11px] text-muted">
          <span className="rounded-full bg-muted-bg px-2 py-1">共 {stats.total} 次</span>
          <span className="rounded-full bg-muted-bg px-2 py-1">成功率 {(stats.success_rate * 100).toFixed(0)}%</span>
          <span className="rounded-full bg-muted-bg px-2 py-1">平均 {formatDuration(stats.avg_elapsed_ms)}</span>
          <span className="rounded-full bg-muted-bg px-2 py-1">平均 {stats.avg_steps ?? '—'} 步</span>
        </div>
      )}

      <div className="mt-3 flex flex-wrap gap-2">
        <select
          value={status}
          onChange={(event) => setStatus(event.target.value)}
          aria-label="按运行状态筛选"
          className="h-8 rounded-lg border border-line bg-surface px-2 text-xs text-ink"
        >
          {STATUS_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <select
          value={role}
          onChange={(event) => setRole(event.target.value)}
          aria-label="按 Agent 角色筛选"
          className="h-8 rounded-lg border border-line bg-surface px-2 text-xs text-ink"
        >
          {ROLE_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <span className="ml-auto self-center text-[11px] text-muted">显示最近 {runs.length} / {runsQuery.data?.total ?? '—'} 条</span>
      </div>

      <div className="mt-3 space-y-2">
        {runsQuery.isLoading && <><Skeleton className="h-20 w-full" /><Skeleton className="h-20 w-full" /></>}
        {runsQuery.isError && (
          <div role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger">
            运行历史加载失败：{String(runsQuery.error)}
            <button className="ml-2 underline" onClick={() => void runsQuery.refetch()}>重试</button>
          </div>
        )}
        {!runsQuery.isLoading && !runsQuery.isError && runs.length === 0 && (
          <div className="rounded-xl border border-dashed border-line px-3 py-6 text-center text-xs text-muted">
            没有符合条件的运行记录。运行一次任务后会出现在这里。
          </div>
        )}
        {runs.map((run) => {
          const statusMeta = runStatusLabel(run.status)
          return (
            <div key={run.id} className="rounded-xl border border-line p-3">
              <div className="line-clamp-2 text-[13px] font-medium leading-5 text-ink">{run.question}</div>
              <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
                <Badge variant={statusMeta.variant}>{statusMeta.label}</Badge>
                <span>{ROLE_LABELS[run.agent_role || ''] || run.agent_role || '—'}</span>
                <span>·</span>
                <span>{run.step_count ?? 0} 步</span>
                <span>·</span>
                <span>{formatDuration(run.elapsed_ms)}</span>
              </div>
              {run.error && <div className="mt-1 line-clamp-2 text-[11px] leading-5 text-danger">{run.error}</div>}
              <div className="mt-2 flex items-center gap-1.5">
                <Button variant="outline" size="sm" onClick={() => onOpen(run.id)}>查看</Button>
                <Button variant="ghost" size="sm" onClick={() => onContinue(run)}>继续执行</Button>
                <span className="ml-auto text-[10.5px] text-muted">{formatDateTime(run.created_at)}</span>
              </div>
            </div>
          )
        })}
      </div>
    </section>
  )
}
