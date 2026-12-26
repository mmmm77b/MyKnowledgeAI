import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Clock3, Play, Plus, Trash2 } from 'lucide-react'
import { apiGet, apiSend } from '../api/client'
import { Badge, Button, EmptyState, MarkdownContent, Skeleton } from '../components/ui'

interface Automation {
  id: number; query: string; interval_minutes: number; enabled: number; kind: string
  hours?: number; save_to_kb?: number; last_run_at?: string | null; last_result?: string | null
}
interface RunItem { id: number; automation_id: number; kind?: string; status?: string; error?: string; elapsed_ms?: number; created_at?: string; result?: string }

export function AutomationsPage() {
  const qc = useQueryClient()
  const [kind, setKind] = useState('briefing')
  const [query, setQuery] = useState('')
  const [minutes, setMinutes] = useState(1440)
  const [hours, setHours] = useState(24)
  const [saveToKb, setSaveToKb] = useState(true)
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const [expanded, setExpanded] = useState<number | null>(null)

  const listQuery = useQuery({
    queryKey: ['automations'],
    queryFn: () => apiGet<{ automations: Automation[] }>('/automations'),
  })
  const runsQuery = useQuery({
    queryKey: ['automation-runs'],
    queryFn: () => apiGet<{ runs: RunItem[] }>('/automations/runs?limit=20'),
  })

  async function reload() {
    await qc.invalidateQueries({ queryKey: ['automations'] })
    await qc.invalidateQueries({ queryKey: ['automation-runs'] })
  }

  async function create() {
    if (kind !== 'briefing' && !query.trim()) {
      setMsg(kind === 'agent' ? '请先填 Agent 任务内容' : '请先填问题')
      return
    }
    setBusy(true)
    setMsg('')
    try {
      await apiSend('/automations', 'POST', {
        query: query.trim(), interval_minutes: minutes, kind, hours, save_to_kb: saveToKb,
      })
      setQuery('')
      setMsg(kind === 'briefing' ? '已新建定时行业简报' : (kind === 'agent' ? '已新建定时 Agent 任务' : '已新建定时研究'))
      await reload()
    } catch (e) { setMsg('新建失败：' + (e as Error).message) } finally { setBusy(false) }
  }

  async function toggle(a: Automation) {
    await apiSend(`/automations/${a.id}`, 'PATCH', { enabled: !a.enabled })
    await reload()
  }

  async function runNow(a: Automation) {
    setMsg(`正在运行 #${a.id}…`)
    try {
      await apiSend(`/automations/${a.id}/run`, 'POST')
      setMsg(`#${a.id} 已执行`)
      await reload()
      setExpanded(a.id)
    } catch (e) { setMsg('运行失败：' + (e as Error).message) }
  }

  async function remove(a: Automation) {
    if (!confirm(`删除自动化 #${a.id}？`)) return
    await apiSend(`/automations/${a.id}`, 'DELETE')
    await reload()
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="h-16 shrink-0 border-b border-line bg-surface px-6 pt-3">
        <div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / 自动化</div>
        <h1 className="text-[17px] font-semibold tracking-tight">自动化</h1>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <div className="mx-auto max-w-5xl space-y-5">
          <section className="rounded-2xl border border-line bg-surface p-4">
            <div className="flex items-center gap-2 text-sm font-semibold"><Plus className="h-4 w-4 text-accent" />新建自动化</div>
            <div className="mt-3 grid gap-2 md:grid-cols-[150px_minmax(0,1fr)]">
              <select value={kind} onChange={(e) => setKind(e.target.value)} className="h-9 rounded-lg border border-line bg-surface px-2.5 text-xs">
                <option value="briefing">定时行业简报</option><option value="qa">定时 RAG 问答</option><option value="agent">定时 Agent 任务</option>
              </select>
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={kind === 'briefing' ? '（可留空）简报查询 / 主题' : '要定时问的问题 / 任务'} className="h-9 rounded-lg border border-line bg-surface px-3 text-sm outline-none focus:border-accent/40" />
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-3 text-[11.5px] text-muted">
              <label>每 <input type="number" min={5} value={minutes} onChange={(e) => setMinutes(Number(e.target.value))} className="w-20 rounded border border-line px-1.5 py-0.5" /> 分钟</label>
              {kind === 'briefing' && <label>统计近 <input type="number" min={1} max={720} value={hours} onChange={(e) => setHours(Number(e.target.value))} className="w-16 rounded border border-line px-1.5 py-0.5" /> 小时</label>}
              {kind === 'briefing' && <label className="flex items-center gap-1"><input type="checkbox" checked={saveToKb} onChange={(e) => setSaveToKb(e.target.checked)} />保存到知识库</label>}
              <Button size="sm" onClick={() => void create()} disabled={busy}>创建</Button>
              {msg && <span className="text-xs text-muted">{msg}</span>}
            </div>
          </section>

          <section>
            <div className="mb-2 flex items-center justify-between"><div className="text-xs font-semibold text-muted">任务列表</div><span className="text-[11px] text-muted">{listQuery.data?.automations.length ?? 0} 个</span></div>
            {listQuery.isLoading && <div className="space-y-2"><Skeleton className="h-24 w-full" /><Skeleton className="h-24 w-full" /></div>}
            {!listQuery.isLoading && listQuery.data?.automations.map((a) => (
              <div key={a.id} className="mb-2 rounded-2xl border border-line bg-surface p-4">
                <div className="flex flex-wrap items-start gap-2">
                  <Badge variant={a.kind === 'briefing' ? 'accent' : 'neutral'}>{a.kind === 'briefing' ? '简报' : a.kind === 'agent' ? 'Agent' : '问答'}</Badge>
                  <div className="min-w-0 flex-1">
                    <div className="text-sm font-medium text-ink">{a.query || 'AI 行业简报'}</div>
                    <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-muted">
                      <span>每 {a.interval_minutes} 分钟</span>
                      {a.kind === 'briefing' && <span>窗口 {a.hours ?? 24}h</span>}
                      <span>{a.enabled ? '已启用' : '已暂停'}</span>
                      <span>上次：{a.last_run_at ? a.last_run_at.slice(0, 19).replace('T', ' ') : '从未'}</span>
                    </div>
                  </div>
                  <div className="flex items-center gap-1">
                    <Button variant="outline" size="sm" onClick={() => void toggle(a)}>{a.enabled ? '暂停' : '启用'}</Button>
                    <Button variant="outline" size="sm" onClick={() => void runNow(a)}><Play className="h-3 w-3" />运行</Button>
                    <Button variant="ghost" size="icon" onClick={() => void remove(a)} title="删除"><Trash2 className="h-3.5 w-3.5" /></Button>
                  </div>
                </div>
                {a.last_result && (
                  <div className="mt-3">
                    <button className="text-[11px] text-accent" onClick={() => setExpanded(expanded === a.id ? null : a.id)}>
                      {expanded === a.id ? '收起结果' : '查看上次结果'}
                    </button>
                    {expanded === a.id && <div className="mt-2 max-h-96 overflow-y-auto rounded-xl border border-line bg-canvas/50 p-3"><MarkdownContent>{a.last_result}</MarkdownContent></div>}
                  </div>
                )}
              </div>
            ))}
            {!listQuery.isLoading && listQuery.data?.automations.length === 0 && <EmptyState icon={Clock3} title="还没有自动化" description="先建一个「定时行业简报」，每天自动帮你汇总。" />}
          </section>

          <section>
            <div className="mb-2 text-xs font-semibold text-muted">最近执行</div>
            <div className="overflow-hidden rounded-xl border border-line bg-surface">
              {(runsQuery.data?.runs ?? []).slice(0, 12).map((r) => (
                <div key={r.id} className="flex items-center gap-3 border-b border-line px-3 py-2 text-[11.5px] last:border-0">
                  <Badge variant={r.status === 'success' ? 'success' : r.status === 'failed' ? 'danger' : 'neutral'}>{r.status || '—'}</Badge>
                  <span className="text-muted">#{r.automation_id} · {r.kind || ''}</span>
                  <span className="text-muted">{r.created_at?.slice(0, 19).replace('T', ' ') || ''}</span>
                  <span className="ml-auto text-muted">{r.elapsed_ms ? Math.round(r.elapsed_ms) + 'ms' : ''}</span>
                </div>
              ))}
              {(!runsQuery.data?.runs || runsQuery.data.runs.length === 0) && <div className="p-4 text-xs text-muted">暂无执行记录</div>}
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}
