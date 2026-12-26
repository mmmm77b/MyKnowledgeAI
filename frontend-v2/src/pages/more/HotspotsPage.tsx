import { useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckSquare, Flame, LoaderCircle, Newspaper, RefreshCw, Save, Square, X } from 'lucide-react'
import { apiGet, apiSend } from '../../api/client'
import { Badge, Button, EmptyState, Skeleton, Textarea } from '../../components/ui'
import { Dialog } from '../../components/Dialog'
import { cn } from '../../lib/utils'

interface HotspotItem { id: number; document_id?: number | null; source_id?: string; [key: string]: unknown }
interface Hotspot {
  title: string
  url: string
  score: number
  sources: string[]
  count: number
  published_at?: string
  document_id?: number | null
  items?: HotspotItem[]
}
interface HotspotsResponse { total_items: number; total_clusters: number; hotspots: Hotspot[] }
interface CrawlSource { id?: string; ok?: boolean; count?: number; error?: string }
interface CrawlState { running: boolean; added?: number; sources?: CrawlSource[]; error?: string }
interface IngestState {
  item_id: number
  running?: boolean
  unknown?: boolean
  needs_text?: boolean
  reason?: string
  error?: string
  document_id?: number | null
}
interface Briefing {
  date: string
  hours: number
  item_count: number
  cluster_count: number
  llm?: boolean
  headline?: string
  overview?: string
  key_points?: string[]
  items?: unknown[]
  markdown?: string
}
interface BriefingSaveResult {
  duplicate?: boolean
  document_id?: number
  title?: string
  total_chunks?: number
  message?: string
}
type ItemPhase = 'running' | 'done' | 'needs_text' | 'error'
interface ItemStatus { phase: ItemPhase; message?: string; reason?: string }
interface PasteTarget { hotspot: Hotspot; itemId: number; reason: string }

function hotspotItem(hotspot: Hotspot): HotspotItem | undefined {
  return hotspot.items?.[0]
}

function isIndexed(hotspot: Hotspot): boolean {
  return Boolean(hotspot.document_id || hotspotItem(hotspot)?.document_id)
}

function sleep(ms: number) {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

function formatCoverage(data?: HotspotsResponse): string {
  const coverage = (data as (HotspotsResponse & { coverage?: { indexed_items?: number; recent_items?: number; index_rate?: number } }) | undefined)?.coverage
  if (!coverage) return ''
  const recent = Number(coverage.recent_items || 0)
  const indexed = Number(coverage.indexed_items || 0)
  const rate = Number(coverage.index_rate || 0)
  return `入库覆盖 ${indexed}/${recent}（${(rate * 100).toFixed(1)}%）`
}

export function HotspotsPage() {
  const qc = useQueryClient()
  const [hours, setHours] = useState(24)
  const [msg, setMsg] = useState('')
  const [refreshing, setRefreshing] = useState(false)
  const [refreshState, setRefreshState] = useState<CrawlState | null>(null)
  const [selectedIds, setSelectedIds] = useState<number[]>([])
  const [batchBusy, setBatchBusy] = useState(false)
  const [singleBusyId, setSingleBusyId] = useState<number | null>(null)
  const [itemStatus, setItemStatus] = useState<Record<number, ItemStatus>>({})
  const [pasteTarget, setPasteTarget] = useState<PasteTarget | null>(null)
  const [pasteBusy, setPasteBusy] = useState(false)
  const [pasteMsg, setPasteMsg] = useState('')
  const [briefing, setBriefing] = useState<Briefing | null>(null)
  const [briefingBusy, setBriefingBusy] = useState(false)
  const [briefingMsg, setBriefingMsg] = useState('')
  const [saveBriefingBusy, setSaveBriefingBusy] = useState(false)

  const query = useQuery({
    queryKey: ['hotspots', hours],
    queryFn: () => apiGet<HotspotsResponse>(`/hotspots?hours=${hours}&limit=30`),
  })

  const hotspots = useMemo(() => query.data?.hotspots ?? [], [query.data])
  const selectableIds = useMemo(
    () => hotspots
      .map((hotspot) => hotspotItem(hotspot))
      .filter((item): item is HotspotItem => Boolean(item && !item.document_id))
      .filter((item) => !hotspots.some((hotspot) => hotspotItem(hotspot)?.id === item.id && isIndexed(hotspot)))
      .map((item) => item.id),
    [hotspots],
  )
  const selectableSet = useMemo(() => new Set(selectableIds), [selectableIds])
  const selectedVisible = selectedIds.filter((id) => selectableSet.has(id))
  const allSelected = selectableIds.length > 0 && selectableIds.every((id) => selectedIds.includes(id))

  useEffect(() => {
    setSelectedIds((prev) => prev.filter((id) => selectableSet.has(id)))
  }, [selectableSet])

  useEffect(() => {
    setBriefing(null)
    setBriefingMsg('')
  }, [hours])

  function updateStatus(itemId: number, status: ItemStatus) {
    setItemStatus((prev) => ({ ...prev, [itemId]: status }))
  }

  async function reloadList() {
    await qc.invalidateQueries({ queryKey: ['hotspots', hours] })
  }

  async function refreshHotspots() {
    if (refreshing) return
    setRefreshing(true)
    setMsg('正在抓取各来源，通常需要几十秒…')
    try {
      await apiSend('/hotspots/refresh', 'POST')
      for (;;) {
        await sleep(2000)
        const state = await apiGet<CrawlState>('/hotspots/refresh/status')
        setRefreshState(state)
        if (!state.running) break
        setMsg('正在抓取各来源，通常需要几十秒…')
      }
      const state = await apiGet<CrawlState>('/hotspots/refresh/status')
      setRefreshState(state)
      const parts = (state.sources ?? []).map((source) => `${source.id ?? '?'}${source.ok ? '✓' : '✗'}`).join(' ')
      setMsg(`抓取完成：新增 ${state.added ?? 0} 条${parts ? ` · ${parts}` : ''}${state.error ? ` · ${state.error}` : ''}`)
      await reloadList()
    } catch (e) {
      setMsg('抓取请求失败：' + (e as Error).message)
    } finally {
      setRefreshing(false)
    }
  }

  function toggleSelected(id: number) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]))
  }

  function toggleAll() {
    if (allSelected) setSelectedIds((prev) => prev.filter((id) => !selectableSet.has(id)))
    else setSelectedIds((prev) => Array.from(new Set([...prev, ...selectableIds])))
  }

  async function ingestOne(hotspot: Hotspot, manualText = ''): Promise<{ result: 'done' | 'needs_text'; reason?: string }> {
    const item = hotspotItem(hotspot)
    if (!item) throw new Error('这条热点没有可收录的条目')
    updateStatus(item.id, { phase: 'running', message: manualText ? '提交正文中…' : '收录中…' })
    await apiSend(`/hotspots/items/${item.id}/ingest`, 'POST', { text: manualText })
    const startedAt = Date.now()
    for (;;) {
      await sleep(1500)
      const state = await apiGet<IngestState>(`/hotspots/items/${item.id}/ingest/status`)
      if (state.unknown) throw new Error('任务不存在')
      if (state.running) {
        updateStatus(item.id, { phase: 'running', message: `收录中 ${Math.round((Date.now() - startedAt) / 1000)}s…` })
        continue
      }
      if (state.needs_text) {
        updateStatus(item.id, { phase: 'needs_text', reason: state.reason || '' })
        return { result: 'needs_text', reason: state.reason || '' }
      }
      if (state.error) throw new Error(state.error)
      updateStatus(item.id, { phase: 'done', message: '已收录，笔记在后台生成' })
      return { result: 'done' }
    }
  }

  async function runSingle(hotspot: Hotspot) {
    const item = hotspotItem(hotspot)
    if (!item || singleBusyId !== null || batchBusy) return
    setSingleBusyId(item.id)
    setMsg('')
    try {
      const result = await ingestOne(hotspot)
      if (result.result === 'needs_text') {
        setPasteTarget({ hotspot, itemId: item.id, reason: result.reason || '' })
      } else {
        setSelectedIds((prev) => prev.filter((id) => id !== item.id))
        setMsg(`已收录：${hotspot.title.slice(0, 40)}…（后台生成笔记）`)
        await reloadList()
      }
    } catch (e) {
      updateStatus(item.id, { phase: 'error', message: (e as Error).message })
      setMsg('收录失败：' + (e as Error).message)
    } finally {
      setSingleBusyId(null)
    }
  }

  async function runBatch() {
    if (batchBusy || refreshing || selectedVisible.length === 0) return
    const jobs = hotspots.filter((hotspot) => {
      const item = hotspotItem(hotspot)
      return item && selectedVisible.includes(item.id) && !isIndexed(hotspot)
    })
    if (!jobs.length) return
    setBatchBusy(true)
    setSelectedIds([])
    setMsg(`准备批量收录 ${jobs.length} 条…`)
    let done = 0
    let needsText = 0
    let failed = 0
    for (let index = 0; index < jobs.length; index++) {
      const hotspot = jobs[index]
      const item = hotspotItem(hotspot)
      if (!item) continue
      setMsg(`批量收录 ${index + 1}/${jobs.length}：${hotspot.title.slice(0, 34)}…`)
      try {
        const result = await ingestOne(hotspot)
        if (result.result === 'done') done++
        else needsText++
      } catch (e) {
        failed++
        updateStatus(item.id, { phase: 'error', message: (e as Error).message })
      }
    }
    await reloadList()
    setMsg(`批量收录结束：成功 ${done} 条，待粘贴正文 ${needsText} 条，失败 ${failed} 条`)
    setBatchBusy(false)
  }

  async function submitPaste(text: string) {
    if (!pasteTarget) return
    setPasteBusy(true)
    setPasteMsg('')
    try {
      const result = await ingestOne(pasteTarget.hotspot, text)
      if (result.result === 'done') {
        setPasteTarget(null)
        setMsg('正文已收录，笔记在后台生成')
        await reloadList()
      } else {
        setPasteMsg('正文仍不足，请检查是否粘贴了完整文章（至少 80 字）')
      }
    } catch (e) {
      setPasteMsg('收录失败：' + (e as Error).message)
    } finally {
      setPasteBusy(false)
    }
  }

  async function generateBriefing() {
    if (briefingBusy) return
    setBriefingBusy(true)
    setBriefingMsg('')
    setMsg('正在聚合热点并生成简报…')
    try {
      const data = await apiGet<Briefing>(`/briefing/daily?hours=${hours}&limit=15`)
      setBriefing(data)
      setMsg('简报已生成')
    } catch (e) {
      setMsg('生成简报失败：' + (e as Error).message)
    } finally {
      setBriefingBusy(false)
    }
  }

  async function saveBriefing() {
    if (!briefing || saveBriefingBusy) return
    setSaveBriefingBusy(true)
    setBriefingMsg('保存中（会重新生成并切片向量）…')
    try {
      const result = await apiSend<BriefingSaveResult>('/briefing/save', 'POST', {
        hours: briefing.hours || hours,
        limit: 15,
        use_llm: true,
      })
      setBriefingMsg(result.duplicate
        ? (result.message || '知识库已有同名简报，已跳过')
        : `已保存到知识库（${result.total_chunks ?? 0} 个片段）`)
      await qc.invalidateQueries({ queryKey: ['documents'] })
      await qc.invalidateQueries({ queryKey: ['health'] })
    } catch (e) {
      setBriefingMsg('保存失败：' + (e as Error).message)
    } finally {
      setSaveBriefingBusy(false)
    }
  }

  const coverageLabel = formatCoverage(query.data)
  const selectableCount = selectableIds.length
  const refreshParts = (refreshState?.sources ?? []).map((source) => `${source.id ?? '?'}${source.ok ? '✓' : '✗'}`).join(' ')

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex min-h-16 shrink-0 items-center justify-between gap-4 border-b border-line bg-surface px-6 py-3">
        <div>
          <h1 className="text-[21px] font-semibold tracking-tight text-ink">AI 热点</h1>
          <div className="mt-0.5 text-xs text-muted">多源抓取 · 同一事件合并 · 按多源佐证、互动量与时效打分</div>
        </div>
        <div className="flex items-center gap-2">
          <select
            value={hours}
            onChange={(event) => setHours(Number(event.target.value))}
            aria-label="时间窗口"
            className="h-9 rounded-lg border border-line bg-surface px-2.5 text-sm text-ink"
          >
            {[6, 12, 24, 48, 72, 168].map((value) => <option key={value} value={value}>近 {value} 小时</option>)}
          </select>
          <Button variant="outline" onClick={() => void refreshHotspots()} disabled={refreshing || batchBusy}>
            {refreshing ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <RefreshCw className="h-3.5 w-3.5" />}
            {refreshing ? '抓取中…' : '立即抓取'}
          </Button>
          <Button variant="outline" onClick={() => void generateBriefing()} disabled={briefingBusy}>
            {briefingBusy ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Newspaper className="h-3.5 w-3.5" />}
            {briefingBusy ? '生成中…' : '生成今日简报'}
          </Button>
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <div className="mx-auto max-w-5xl space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
            <span className="rounded-full bg-muted-bg px-2.5 py-1">近 {hours}h 原始资讯 {query.data?.total_items ?? '—'}</span>
            <span className="rounded-full bg-muted-bg px-2.5 py-1">热点事件 {query.data?.total_clusters ?? '—'}</span>
            {coverageLabel && <span className="rounded-full bg-muted-bg px-2.5 py-1">{coverageLabel}</span>}
            {refreshParts && <span className="rounded-full bg-muted-bg px-2.5 py-1">上次抓取：{refreshParts}</span>}
            <button type="button" onClick={() => void reloadList()} className="ml-auto rounded-md px-2 py-1 text-muted hover:bg-muted-bg hover:text-ink">
              重新加载列表
            </button>
          </div>

          {msg && (
            <div role="status" className={cn('rounded-lg px-3 py-2 text-xs leading-5', msg.includes('失败：') || /失败 [1-9]/.test(msg) ? 'bg-danger-soft text-danger' : 'bg-accent-soft text-accent')}>
              {msg}
            </div>
          )}

          {briefing && (
            <section className="rounded-2xl border border-line bg-surface p-4">
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h2 className="text-base font-semibold text-ink">{briefing.headline || 'AI 行业简报'}</h2>
                  <div className="mt-1 text-xs text-muted">
                    {briefing.date} · 过去 {briefing.hours} 小时 · 资讯 {briefing.item_count} 条 · 热点 {briefing.cluster_count} 个 · {briefing.llm ? 'LLM 摘要' : '规则摘要'}
                  </div>
                </div>
                <Button variant="ghost" size="icon" title="收起简报" aria-label="收起简报" onClick={() => setBriefing(null)}>
                  <X className="h-4 w-4" />
                </Button>
              </div>
              {briefing.overview && <p className="mt-3 text-sm leading-6 text-ink">{briefing.overview}</p>}
              {(briefing.key_points?.length ?? 0) > 0 && (
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-ink">
                  {briefing.key_points?.map((point, index) => <li key={index}>{point}</li>)}
                </ul>
              )}
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <Button size="sm" onClick={() => void saveBriefing()} disabled={saveBriefingBusy}>
                  {saveBriefingBusy ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
                  {saveBriefingBusy ? '保存中…' : '保存到知识库'}
                </Button>
                {briefingMsg && <span role="status" className="text-xs text-muted">{briefingMsg}</span>}
              </div>
            </section>
          )}

          <div className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-surface px-3 py-2 text-xs">
            <button
              type="button"
              onClick={toggleAll}
              disabled={refreshing || batchBusy || selectableCount === 0}
              className="inline-flex items-center gap-1.5 text-muted hover:text-ink disabled:opacity-50"
            >
              {allSelected ? <CheckSquare className="h-4 w-4 text-accent" /> : <Square className="h-4 w-4" />}
              {allSelected ? '取消全选' : '全选可见未收录'}
            </button>
            <span className="text-muted">未收录 {selectableCount} 条</span>
            <Button size="sm" className="ml-auto" disabled={batchBusy || refreshing || selectedVisible.length === 0} onClick={() => void runBatch()}>
              {batchBusy ? '批量收录中…' : `收录选中 ${selectedVisible.length} 条`}
            </Button>
            <span className="text-muted">按顺序处理，可能需要几分钟</span>
          </div>

          {query.isLoading && <div className="space-y-2"><Skeleton className="h-20 w-full" /><Skeleton className="h-20 w-full" /></div>}
          {query.isError && (
            <div role="alert" className="rounded-xl border border-danger/20 bg-danger-soft p-3 text-xs text-danger">
              热点加载失败：{String(query.error)}
              <button className="ml-2 underline" onClick={() => void query.refetch()}>重试</button>
            </div>
          )}

          {!query.isLoading && !query.isError && hotspots.map((hotspot) => {
            const item = hotspotItem(hotspot)
            const status = item ? itemStatus[item.id] : undefined
            const indexed = isIndexed(hotspot)
            const selectable = Boolean(item && !indexed)
            return (
              <div key={hotspot.url} className={cn('rounded-xl border bg-surface p-3.5', status?.phase === 'needs_text' ? 'border-warning/30' : 'border-line')}>
                <div className="flex flex-wrap items-start gap-3">
                  {selectable && item && (
                    <input
                      type="checkbox"
                      checked={selectedIds.includes(item.id)}
                      onChange={() => toggleSelected(item.id)}
                      disabled={batchBusy || refreshing}
                      aria-label={`选择批量收录：${hotspot.title}`}
                      className="mt-1 h-4 w-4 accent-[var(--color-accent)]"
                    />
                  )}
                  <div className="min-w-0 flex-1">
                    <a href={hotspot.url} target="_blank" rel="noreferrer" className="text-[14px] font-medium leading-5 text-ink hover:text-accent">{hotspot.title}</a>
                    <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                      {hotspot.sources.map((source) => <Badge key={source}>{source}</Badge>)}
                      <span>多源 {hotspot.count} 条</span>
                      <span>热度 {Number(hotspot.score).toFixed(2)}</span>
                      {hotspot.published_at && <span>{hotspot.published_at.slice(0, 16).replace('T', ' ')}</span>}
                    </div>
                    {status && (
                      <div role="status" className={cn('mt-2 text-xs leading-5', status.phase === 'error' ? 'text-danger' : status.phase === 'needs_text' ? 'text-warning' : 'text-muted')}>
                        {status.phase === 'running' && status.message}
                        {status.phase === 'done' && status.message}
                        {status.phase === 'error' && `收录失败：${status.message}`}
                        {status.phase === 'needs_text' && `自动抓取失败：${status.reason || '需要手动粘贴正文'}`}
                      </div>
                    )}
                  </div>
                  <div className="flex shrink-0 flex-wrap items-center justify-end gap-1.5">
                    {indexed && status?.phase !== 'done' && <Badge variant="success">已收录</Badge>}
                    {status?.phase === 'needs_text' && item && (
                      <Button variant="outline" size="sm" onClick={() => setPasteTarget({ hotspot, itemId: item.id, reason: status.reason || '' })}>
                        粘贴正文
                      </Button>
                    )}
                    {status?.phase === 'error' && item && (
                      <Button variant="outline" size="sm" onClick={() => void runSingle(hotspot)} disabled={singleBusyId !== null || batchBusy}>
                        重试收录
                      </Button>
                    )}
                    {selectable && !status && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => void runSingle(hotspot)}
                        disabled={singleBusyId !== null || batchBusy || refreshing}
                      >
                        {singleBusyId === item?.id ? '提交中…' : '收录到知识库'}
                      </Button>
                    )}
                    {status?.phase === 'running' && (
                      <span className="inline-flex items-center gap-1 text-xs text-muted"><LoaderCircle className="h-3.5 w-3.5 animate-spin" />{status.message}</span>
                    )}
                  </div>
                </div>
              </div>
            )
          })}

          {!query.isLoading && !query.isError && hotspots.length === 0 && (
            <EmptyState icon={Flame} title="这个时间窗口没有热点" description="点「立即抓取」抓一轮，或换一个时间窗口。" />
          )}
        </div>
      </div>

      <PasteDialog
        target={pasteTarget}
        busy={pasteBusy}
        message={pasteMsg}
        onClose={() => { if (!pasteBusy) { setPasteTarget(null); setPasteMsg('') } }}
        onSubmit={(text) => void submitPaste(text)}
      />
    </div>
  )
}

function PasteDialog({
  target,
  busy,
  message,
  onClose,
  onSubmit,
}: {
  target: PasteTarget | null
  busy: boolean
  message: string
  onClose: () => void
  onSubmit: (text: string) => void
}) {
  const [text, setText] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    setText('')
    setError('')
  }, [target?.itemId])

  if (!target) return null
  const currentError = error || message

  function submit() {
    const value = text.trim()
    if (value.length < 80) {
      setError('正文太短（至少 80 字）')
      return
    }
    setError('')
    onSubmit(value)
  }

  return (
    <Dialog
      open
      onClose={busy ? () => undefined : onClose}
      title="自动抓取失败，请粘贴正文"
      description={target.hotspot.title}
      maxWidth="max-w-xl"
      footer={
        <>
          <Button variant="outline" size="sm" onClick={onClose} disabled={busy}>取消</Button>
          <Button size="sm" onClick={submit} disabled={busy}>{busy ? '提交中…' : '提交并收录'}</Button>
        </>
      }
    >
      <div className="space-y-2.5">
        {target.reason && <p className="rounded-lg bg-warning-soft px-3 py-2 text-xs leading-5 text-warning">{target.reason}</p>}
        <p className="text-xs leading-5 text-muted">打开原文 → Ctrl+A 全选 → Ctrl+C → 粘贴到下面；至少 80 字。</p>
        <Textarea
          data-autofocus
          value={text}
          onChange={(event) => setText(event.target.value)}
          rows={9}
          placeholder="把文章正文粘贴到这里…"
          disabled={busy}
          aria-label="手动粘贴的正文"
        />
        {currentError && <div role="alert" className="text-xs leading-5 text-danger">{currentError}</div>}
      </div>
    </Dialog>
  )
}
