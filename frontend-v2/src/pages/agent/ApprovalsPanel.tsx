import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, ShieldAlert, X } from 'lucide-react'
import { apiGet, apiSend } from '../../api/client'
import { Badge, Button, Skeleton } from '../../components/ui'
import { Dialog } from '../../components/Dialog'
import type { AgentApproval, AgentResult } from './types'

export function ApprovalsPanel({ onDecided }: { onDecided: (result: AgentResult, approved: boolean) => void }) {
  const qc = useQueryClient()
  const [selected, setSelected] = useState<AgentApproval | null>(null)
  const [busyId, setBusyId] = useState<number | null>(null)
  const [error, setError] = useState('')

  const query = useQuery({
    queryKey: ['agent-approvals', 'pending'],
    queryFn: () => apiGet<{ total: number; approvals: AgentApproval[] }>('/agent/approvals?status=pending&limit=20'),
    refetchInterval: 15_000,
  })

  async function decide(approval: AgentApproval, approved: boolean) {
    setBusyId(approval.id)
    setError('')
    try {
      const data = await apiSend<AgentResult>(`/agent/approvals/${approval.id}`, 'POST', { approved })
      setSelected(null)
      await qc.invalidateQueries({ queryKey: ['agent-approvals'] })
      await qc.invalidateQueries({ queryKey: ['agent-runs'] })
      await qc.invalidateQueries({ queryKey: ['agent-stats'] })
      onDecided(data, approved)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusyId(null)
    }
  }

  const approvals = query.data?.approvals ?? []

  return (
    <section className="rounded-2xl border border-line bg-surface p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-ink">
          <ShieldAlert className="h-4 w-4 text-warning" />
          待确认工具调用
        </div>
        <Badge variant={approvals.length ? 'warning' : 'neutral'}>{approvals.length}</Badge>
      </div>
      <div className="mt-1 text-xs leading-5 text-muted">Agent 调用敏感工具前会在这里等待允许或拒绝。</div>

      <div className="mt-3 space-y-2">
        {query.isLoading && <Skeleton className="h-20 w-full" />}
        {query.isError && (
          <div role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger">
            待确认列表加载失败：{String(query.error)}
            <button className="ml-2 underline" onClick={() => void query.refetch()}>重试</button>
          </div>
        )}
        {!query.isLoading && !query.isError && approvals.length === 0 && (
          <div className="rounded-xl border border-dashed border-line px-3 py-5 text-center text-xs text-muted">没有待确认的工具调用。</div>
        )}
        {approvals.map((approval) => (
          <div key={approval.id} className="rounded-xl border border-warning/25 bg-warning-soft/50 p-3">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge variant="warning">{approval.tool || '工具'}</Badge>
                  <span className="text-[11px] text-muted">#{approval.id}</span>
                </div>
                <p className="mt-1.5 line-clamp-3 text-xs leading-5 text-ink">{approval.preview || '该工具调用没有预览说明。'}</p>
              </div>
              <Button variant="outline" size="sm" onClick={() => { setError(''); setSelected(approval) }}>查看并确认</Button>
            </div>
          </div>
        ))}
        {error && <div role="alert" className="rounded-lg bg-danger-soft px-3 py-2 text-xs text-danger">{error}</div>}
      </div>

      <Dialog
        open={selected !== null}
        onClose={busyId !== null ? () => undefined : () => setSelected(null)}
        title="确认工具调用"
        description={selected ? `Agent 想要调用 ${selected.tool || '工具'}。允许后会继续执行；拒绝则跳过该工具。` : undefined}
        maxWidth="max-w-lg"
        footer={selected ? (
          <>
            <Button
              variant="outline"
              size="sm"
              className="border-danger/30 text-danger hover:bg-danger-soft"
              disabled={busyId === selected.id}
              onClick={() => void decide(selected, false)}
            >
              <X className="h-3.5 w-3.5" />拒绝
            </Button>
            <Button size="sm" disabled={busyId === selected.id} onClick={() => void decide(selected, true)}>
              <Check className="h-3.5 w-3.5" />{busyId === selected.id ? '继续执行中…' : '允许执行'}
            </Button>
          </>
        ) : undefined}
      >
        {selected && (
          <div className="space-y-3 text-xs">
            {selected.preview && (
              <div className="rounded-lg border border-line bg-canvas/60 p-3 leading-5 text-ink whitespace-pre-wrap">{selected.preview}</div>
            )}
            <div>
              <div className="mb-1 font-medium text-muted">调用参数</div>
              <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-canvas p-3 text-[11.5px] leading-5 text-muted">
                {JSON.stringify(selected.args || {}, null, 2)}
              </pre>
            </div>
            {selected.created_at && <div className="text-muted">创建时间：{selected.created_at}</div>}
            {error && <div role="alert" className="rounded-lg bg-danger-soft px-3 py-2 leading-5 text-danger">{error}</div>}
          </div>
        )}
      </Dialog>
    </section>
  )
}
