import { useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Database, History, LoaderCircle, Play, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { apiGet, apiSend, fetchSpaces } from '../api/client'
import { Badge, Button, EmptyState, Skeleton } from '../components/ui'
import { ConfirmDialog } from '../components/Dialog'
import { formatDateTime } from '../lib/utils'

interface SourceBackend { impl?: string; url?: string; [key: string]: unknown }
interface SourceItem {
  id: string; name: string; weight: number; enabled: boolean; backends?: SourceBackend[]
  kb_space_id?: number | null; [key: string]: unknown
}
interface SourceHealth { id: string; ok?: boolean | null; backend?: string; latency_ms?: number; last_error?: string }
interface WatchItem {
  id: number; source_type: string; source_ref: string; title?: string; enabled?: boolean | number
  interval_minutes?: number; last_synced_at?: string; next_sync_at?: string; fail_count?: number
  last_error?: string; space_id?: number; last_run?: { status?: string; message?: string } | null
}
interface WatchRun {
  id: number
  status: string
  document_id?: number | null
  message?: string
  created_at?: string
}
interface SchedulerState { enabled?: number | boolean; interval_minutes?: number; last_run_at?: string; next_run_at?: string; running?: boolean; last_error?: string }

function watchRunStatus(status?: string): { label: string; variant: 'success' | 'warning' | 'danger' | 'neutral' | 'accent' } {
  switch (status) {
    case 'success': return { label: '成功', variant: 'success' }
    case 'unchanged': return { label: '无变化', variant: 'neutral' }
    case 'failed': return { label: '失败', variant: 'danger' }
    case 'stopped': return { label: '已自动停止', variant: 'danger' }
    case 'disabled': return { label: '已停用', variant: 'neutral' }
    default: return { label: status || '未知', variant: 'neutral' }
  }
}

export function SourcesPage() {
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const [kind, setKind] = useState('url')
  const [value, setValue] = useState('')
  const [intervalMin, setIntervalMin] = useState(30)
  const [spaceId, setSpaceId] = useState('0')
  const [busy, setBusy] = useState(false)
  const [savingSourceId, setSavingSourceId] = useState<string | null>(null)
  const [runningWatchId, setRunningWatchId] = useState<number | null>(null)
  const [expandedWatchId, setExpandedWatchId] = useState<number | null>(null)
  const [stopTarget, setStopTarget] = useState<WatchItem | null>(null)
  const [stopping, setStopping] = useState(false)

  const configQuery = useQuery({
    queryKey: ['sources-config'],
    queryFn: () => apiGet<{ sources: SourceItem[]; settings?: Record<string, unknown> }>('/sources/config'),
  })
  const healthQuery = useQuery({ queryKey: ['sources-health'], queryFn: () => apiGet<{ sources: SourceHealth[] }>('/sources/health') })
  const spacesQuery = useQuery({ queryKey: ['spaces'], queryFn: fetchSpaces })
  const watchesQuery = useQuery({ queryKey: ['watches'], queryFn: () => apiGet<{ watches: WatchItem[] }>('/watches') })
  const schedulerQuery = useQuery({ queryKey: ['scheduler'], queryFn: () => apiGet<SchedulerState>('/scheduler') })

  const healthById = useMemo(() => {
    const map: Record<string, SourceHealth> = {}
    ;(healthQuery.data?.sources ?? []).forEach((h) => { map[h.id] = h })
    return map
  }, [healthQuery.data])
  const allSpaces = spacesQuery.data?.spaces ?? []
  const spaceName = (id?: number | null) => {
    if (!id) return '未分组'
    return allSpaces.find((s) => s.id === id)?.name ?? `空间 #${id}`
  }

  async function refreshAll() {
    await Promise.all([
      qc.invalidateQueries({ queryKey: ['sources-config'] }), qc.invalidateQueries({ queryKey: ['sources-health'] }),
      qc.invalidateQueries({ queryKey: ['watches'] }), qc.invalidateQueries({ queryKey: ['scheduler'] }),
      qc.invalidateQueries({ queryKey: ['watch-runs'] }),
    ])
  }

  async function toggleSource(source: SourceItem, enabled: boolean) {
    setSavingSourceId(source.id)
    setMsg('')
    try {
      await apiSend(`/sources/${source.id}`, 'PUT', { ...source, enabled })
      await refreshAll()
      setMsg(`已${enabled ? '启用' : '停用'}采集源「${source.name}」`)
    } catch (e) {
      setMsg('保存失败：' + (e as Error).message)
    } finally {
      setSavingSourceId(null)
    }
  }

  async function changeSourceSpace(source: SourceItem, value: string) {
    setSavingSourceId(source.id)
    setMsg('')
    try {
      const kbSpaceId = value === '' ? null : Number(value)
      await apiSend(`/sources/${source.id}`, 'PUT', { ...source, kb_space_id: kbSpaceId })
      await refreshAll()
      setMsg(kbSpaceId === null
        ? `已关闭「${source.name}」的直连知识库`
        : `「${source.name}」直连知识库：${spaceName(kbSpaceId)}`)
    } catch (e) {
      setMsg('保存失败：' + (e as Error).message)
    } finally {
      setSavingSourceId(null)
    }
  }

  async function addWatch() {
    const v = value.trim()
    if (!v) { setMsg(kind === 'url' ? '请输入网页 URL' : '请输入 owner/repo'); return }
    setBusy(true); setMsg('正在接入…')
    try {
      const path = kind === 'url' ? '/watches/url' : '/watches/github'
      const payload = kind === 'url'
        ? { url: v, interval_minutes: intervalMin, space_id: Number(spaceId) || 0 }
        : { repo: v, interval_minutes: intervalMin, space_id: Number(spaceId) || 0 }
      const data = await apiSend<{ watch: WatchItem }>(path, 'POST', payload)
      setMsg(`已接入 ${data.watch.source_ref} → ${spaceName(Number(spaceId) || 0)}，首轮同步已开始`)
      setValue('')
      await refreshAll()
    } catch (e) { setMsg('接入失败：' + (e as Error).message) } finally { setBusy(false) }
  }

  async function runWatch(w: WatchItem) {
    if (runningWatchId !== null) return
    setRunningWatchId(w.id)
    setMsg(`正在同步 ${w.title || w.source_ref}…`)
    try { await apiSend(`/watches/${w.id}/run`, 'POST'); await refreshAll(); setMsg('同步完成') }
    catch (e) { setMsg('同步失败：' + (e as Error).message) }
    finally { setRunningWatchId(null) }
  }
  async function stopWatch(w: WatchItem | null) {
    if (!w) return
    setStopping(true)
    try {
      await apiSend(`/watches/${w.id}`, 'DELETE')
      setStopTarget(null)
      await refreshAll()
      setMsg('已停止监视，已收录文档保留在知识库中')
    } catch (e) {
      setMsg('停止监视失败：' + (e as Error).message)
    } finally {
      setStopping(false)
    }
  }
  async function runCrawl() {
    setMsg('已触发立即抓取')
    await apiSend('/scheduler/run-now', 'POST')
    await refreshAll()
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-line bg-surface px-6">
        <div>
          <div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / 数据源</div>
          <h1 className="text-[17px] font-semibold tracking-tight">数据源</h1>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" size="sm" onClick={() => void runCrawl()}><Play className="h-3 w-3" />立即抓取</Button>
          <Button variant="ghost" size="icon" onClick={() => void refreshAll()}><RefreshCw className="h-4 w-4" /></Button>
        </div>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <div className="mx-auto max-w-5xl space-y-5">
          <section className="grid gap-4 md:grid-cols-[minmax(0,1fr)_auto]">
            <div className="rounded-2xl border border-line bg-surface p-4">
              <div className="text-sm font-semibold">抓取调度</div>
              <div className="mt-2 flex flex-wrap gap-2 text-[11.5px] text-muted">
                {schedulerQuery.data?.enabled ? <Badge variant="success">自动抓取 已启用</Badge> : <Badge variant="warning">自动抓取 已关闭</Badge>}
                <span>每 {schedulerQuery.data?.interval_minutes ?? 30} 分钟</span>
                <span>上次：{schedulerQuery.data?.last_run_at?.slice(0, 16).replace('T', ' ') || '从未'}</span>
                <span>下次：{schedulerQuery.data?.next_run_at?.slice(0, 16).replace('T', ' ') || '—'}</span>
                {schedulerQuery.data?.running && <Badge variant="accent">正在抓取…</Badge>}
              </div>
              {msg && <div className="mt-2 text-xs text-muted">{msg}</div>}
            </div>
            <div className="rounded-2xl border border-line bg-surface p-4 md:w-72">
              <div className="text-sm font-semibold">数据源 → 知识库</div>
              <div className="mt-1 text-[11px] leading-5 text-muted">网页 URL / GitHub 项目，定时同步并按空间自动解析。</div>
            </div>
          </section>

          <section className="rounded-2xl border border-line bg-surface p-4">
            <div className="flex items-center gap-2 text-sm font-semibold"><Plus className="h-4 w-4 text-accent" />接入数据源</div>
            <div className="mt-3 grid gap-2 md:grid-cols-[120px_minmax(0,1fr)_140px_130px_auto]">
              <select value={kind} onChange={(e) => setKind(e.target.value)} className="h-9 rounded-lg border border-line bg-surface px-2.5 text-xs">
                <option value="url">网页 URL</option><option value="github_repo">GitHub 项目</option>
              </select>
              <input value={value} onChange={(e) => setValue(e.target.value)} placeholder={kind === 'url' ? 'https://example.com/article' : 'owner/repo'} className="h-9 rounded-lg border border-line bg-surface px-3 text-sm outline-none focus:border-accent/40" />
              <select value={spaceId} onChange={(e) => setSpaceId(e.target.value)} className="h-9 rounded-lg border border-line bg-surface px-2.5 text-xs">
                <option value="0">知识空间：未分组</option>
                {(spacesQuery.data?.spaces ?? []).filter((s) => !s.archived).map((s) => <option key={s.id} value={String(s.id)}>{s.name} ({s.document_count ?? 0})</option>)}
              </select>
              <select value={intervalMin} onChange={(e) => setIntervalMin(Number(e.target.value))} className="h-9 rounded-lg border border-line bg-surface px-2.5 text-xs">
                {[5, 15, 30, 60, 360, 1440].map((n) => <option key={n} value={n}>每 {n < 60 ? `${n} 分钟` : n === 60 ? '1 小时' : n === 360 ? '6 小时' : '天'}</option>)}
              </select>
              <Button onClick={() => void addWatch()} disabled={busy}>{busy ? '接入中…' : '接入知识库'}</Button>
            </div>
          </section>

          <section>
            <div className="mb-2 flex items-center justify-between"><div className="text-xs font-semibold text-muted">已接入的知识库数据源</div><span className="text-[11px] text-muted">{watchesQuery.data?.watches.length ?? 0} 个</span></div>
            <div className="space-y-2">
              {watchesQuery.data?.watches.map((w) => (
                <div key={w.id} className="rounded-xl border border-line bg-surface px-3.5 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge variant="accent">{w.source_type === 'url' ? '网页' : 'GitHub'}</Badge>
                    {!w.enabled && <Badge variant="neutral">已停用</Badge>}
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[12.5px] font-medium text-ink">{w.title || w.source_ref}</div>
                      <div className="mt-0.5 text-[10.5px] text-muted">空间：{spaceName(w.space_id)} · 每 {w.interval_minutes} 分钟 · 上次 {w.last_synced_at?.slice(0, 16).replace('T', ' ') || '—'} · 失败 {w.fail_count ?? 0}/5</div>
                      {w.last_run?.status && (
                        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-muted">
                          <Badge variant={watchRunStatus(w.last_run.status).variant}>最近：{watchRunStatus(w.last_run.status).label}</Badge>
                          {w.last_run.message && <span className="line-clamp-1">{w.last_run.message}</span>}
                        </div>
                      )}
                    </div>
                    <Button variant="outline" size="sm" onClick={() => void runWatch(w)} disabled={runningWatchId !== null || !w.enabled}>
                      {runningWatchId === w.id ? <LoaderCircle className="h-3 w-3 animate-spin" /> : <Play className="h-3 w-3" />}
                      {runningWatchId === w.id ? '同步中…' : '同步'}
                    </Button>
                    <Button variant="ghost" size="sm" onClick={() => setExpandedWatchId((prev) => prev === w.id ? null : w.id)}>
                      <History className="h-3 w-3" />{expandedWatchId === w.id ? '收起历史' : '同步历史'}
                    </Button>
                    {w.enabled && (
                      <Button variant="ghost" size="icon" onClick={() => setStopTarget(w)} title="停止监视" aria-label={`停止监视 ${w.title || w.source_ref}`}><Trash2 className="h-3.5 w-3.5" /></Button>
                    )}
                  </div>
                  {expandedWatchId === w.id && <WatchRuns watchId={w.id} />}
                </div>
              ))}
              {!watchesQuery.isLoading && watchesQuery.data?.watches.length === 0 && <div className="rounded-xl border border-dashed border-line p-5 text-center text-xs text-muted">还没有接入 URL / GitHub 数据源。</div>}
            </div>
          </section>

          <section>
            <div className="mb-2 text-xs font-semibold text-muted">采集源（抓取设置）</div>
            {configQuery.isLoading && <div className="space-y-2"><Skeleton className="h-16 w-full" /><Skeleton className="h-16 w-full" /></div>}
            {configQuery.data?.sources.map((s) => {
              const health = healthById[s.id]
              return (
                <div key={s.id} className="mb-2 rounded-xl border border-line bg-surface px-3.5 py-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <input type="checkbox" checked={s.enabled} onChange={(e) => void toggleSource(s, e.target.checked)} title="启用/停用采集源" />
                    <div className="min-w-0 flex-1">
                      <div className="text-[12.5px] font-medium text-ink">{s.name} <span className="ml-1 text-[10.5px] font-normal text-muted">{s.id}</span></div>
                      <div className="mt-0.5 flex flex-wrap gap-2 text-[10.5px] text-muted">
                        <span>权重 {s.weight}</span><span>{s.backends?.length ?? 0} 个后端</span>
                        {health?.ok === false && <span className="text-danger">{health.last_error?.slice(0, 80)}</span>}
                      </div>
                      <label className="mt-1.5 inline-flex items-center gap-1.5 text-[11px] text-muted">
                        <span>直连知识库</span>
                        <select
                          aria-label={`${s.name} 直连知识库`}
                          value={s.kb_space_id === null || s.kb_space_id === undefined ? '' : String(s.kb_space_id)}
                          onChange={(event) => void changeSourceSpace(s, event.target.value)}
                          disabled={savingSourceId === s.id}
                          className="h-7 rounded-md border border-line bg-surface px-1.5 text-[11px] text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/20 disabled:opacity-60"
                        >
                          <option value="">不直连（只进热点候选池）</option>
                          <option value="0">未分组</option>
                          {allSpaces.map((space) => (
                            <option key={space.id} value={space.id}>{space.name}{space.archived ? '（已归档）' : ''}</option>
                          ))}
                        </select>
                      </label>
                    </div>
                    {health?.ok === true ? <Badge variant="success">上次成功</Badge> : health?.ok === false ? <Badge variant="danger">上次失败</Badge> : <Badge>未运行</Badge>}
                  </div>
                </div>
              )
            })}
            {!configQuery.isLoading && configQuery.data?.sources.length === 0 && <EmptyState icon={Database} title="还没有采集源" />}
          </section>
        </div>
      </div>
      <ConfirmDialog
        open={stopTarget !== null}
        title={stopTarget ? `停止监视「${stopTarget.title || stopTarget.source_ref}」？` : '停止监视？'}
        description="停止后不再定时同步；已经收录的文档会保留在知识库中。之后可重新接入一个新数据源。"
        confirmLabel="停止监视"
        danger
        busy={stopping}
        onCancel={() => setStopTarget(null)}
        onConfirm={() => void stopWatch(stopTarget)}
      />
    </div>
  )
}

function WatchRuns({ watchId }: { watchId: number }) {
  const query = useQuery({
    queryKey: ['watch-runs', watchId],
    queryFn: () => apiGet<{ runs: WatchRun[] }>(`/watches/${watchId}/runs?limit=20`),
  })
  return (
    <div className="mt-3 border-t border-line pt-3">
      <div className="mb-2 text-xs font-semibold text-muted">同步历史</div>
      {query.isLoading && <div className="space-y-1.5"><Skeleton className="h-8 w-full" /><Skeleton className="h-8 w-full" /></div>}
      {query.isError && <div role="alert" className="text-xs text-danger">同步历史加载失败：{String(query.error)}</div>}
      {!query.isLoading && !query.isError && (query.data?.runs.length ?? 0) === 0 && (
        <div className="rounded-lg border border-dashed border-line px-3 py-4 text-center text-xs text-muted">还没有同步记录。</div>
      )}
      <div className="space-y-1.5">
        {query.data?.runs.map((run) => {
          const meta = watchRunStatus(run.status)
          return (
            <div key={run.id} className="flex flex-wrap items-start gap-2 rounded-lg bg-canvas/60 px-3 py-2 text-xs">
              <Badge variant={meta.variant}>{meta.label}</Badge>
              <span className="min-w-0 flex-1 leading-5 text-muted">
                {run.message || (run.document_id ? `文档 #${run.document_id}` : '没有说明')}
                {run.document_id && run.message ? ` · 文档 #${run.document_id}` : ''}
              </span>
              <span className="shrink-0 text-[11px] text-muted">{formatDateTime(run.created_at)}</span>
            </div>
          )
        })}
      </div>
    </div>
  )
}
