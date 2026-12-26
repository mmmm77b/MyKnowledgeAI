import { useDeferredValue, useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useSearchParams } from 'react-router-dom'
import * as Tabs from '@radix-ui/react-tabs'
import {
  AlertCircle,
  BookOpen,
  ChevronRight,
  Database,
  ExternalLink,
  FileText,
  Hash,
  Inbox,
  Layers,
  LibraryBig,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Upload,
  Wand2,
} from 'lucide-react'
import {
  API_BASE,
  apiGet,
  apiSend,
  fetchChunks,
  fetchDocument,
  fetchDocuments,
  fetchHealth,
  fetchSpaces,
} from '../api/client'
import type { DocumentDetail, DocumentSummary } from '../api/types'
import { cn, formatDateTime } from '../lib/utils'
import {
  Badge,
  Button,
  EmptyState,
  Input,
  MarkdownContent,
  Skeleton,
} from '../components/ui'

const STATUS_META: Record<string, { label: string; variant: 'success' | 'warning' | 'neutral' }> = {
  active: { label: '已收录', variant: 'success' },
  pending: { label: '待分类', variant: 'warning' },
  skipped: { label: '已跳过', variant: 'neutral' },
}

function statusMeta(status?: string) {
  return STATUS_META[status || 'pending'] ?? { label: status || '未知', variant: 'neutral' as const }
}

export function KnowledgePage() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const spaceParam = searchParams.get('space') ?? 'all'
  const status = searchParams.get('status') ?? ''
  const tagParam = searchParams.get('tag') ?? ''
  const qFromUrl = searchParams.get('q') ?? ''
  const docParam = searchParams.get('doc')
  const selectedDocId = docParam && Number.isFinite(Number(docParam)) ? Number(docParam) : null

  const [query, setQuery] = useState(qFromUrl)
  const [showAdd, setShowAdd] = useState(false)
  const [addMsg, setAddMsg] = useState('')
  const [addBusy, setAddBusy] = useState(false)
  const [pageUrl, setPageUrl] = useState('')
  const [videoUrl, setVideoUrl] = useState('')
  const [picked, setPicked] = useState<number[]>([])
  const deferredQuery = useDeferredValue(query)

  useEffect(() => {
    setQuery((prev) => (prev === qFromUrl ? prev : qFromUrl))
  }, [qFromUrl])

  useEffect(() => {
    const timer = window.setTimeout(() => {
      const current = searchParams.get('q') ?? ''
      if (current === deferredQuery) return
      const next = new URLSearchParams(searchParams)
      if (deferredQuery) next.set('q', deferredQuery)
      else next.delete('q')
      setSearchParams(next, { replace: true })
    }, 250)
    return () => window.clearTimeout(timer)
  }, [deferredQuery, searchParams, setSearchParams])

  function updateParams(patch: Record<string, string | null>) {
    const next = new URLSearchParams(searchParams)
    Object.entries(patch).forEach(([key, value]) => {
      if (value) next.set(key, value)
      else next.delete(key)
    })
    setSearchParams(next, { replace: true })
  }

  const parsedSpaceId = spaceParam === 'all' || spaceParam === '' ? undefined : Number(spaceParam)
  const filter = {
    space_id: parsedSpaceId !== undefined && Number.isFinite(parsedSpaceId) ? parsedSpaceId : undefined,
    status: status || undefined,
    tag: tagParam || undefined,
    q: deferredQuery.trim() || undefined,
  }

  const spacesQuery = useQuery({ queryKey: ['spaces'], queryFn: fetchSpaces, staleTime: 30_000 })
  const healthQuery = useQuery({ queryKey: ['health'], queryFn: fetchHealth, staleTime: 30_000 })
  const docsQuery = useQuery({
    queryKey: ['documents', filter],
    queryFn: () => fetchDocuments({ ...filter, limit: 80, offset: 0 }),
  })
  const detailQuery = useQuery({
    queryKey: ['document', selectedDocId],
    queryFn: () => fetchDocument(selectedDocId as number),
    enabled: selectedDocId !== null,
  })
  const chunksQuery = useQuery({
    queryKey: ['chunks', selectedDocId],
    queryFn: () => fetchChunks(selectedDocId as number),
    enabled: selectedDocId !== null,
  })

  const spaces = useMemo(
    () => (spacesQuery.data?.spaces ?? []).filter((s) => !s.archived),
    [spacesQuery.data],
  )
  const documents = docsQuery.data?.documents ?? []

  function refreshAll() {
    void spacesQuery.refetch()
    void healthQuery.refetch()
    void docsQuery.refetch()
    if (selectedDocId !== null) {
      void detailQuery.refetch()
      void chunksQuery.refetch()
    }
  }

  async function afterAdd() {
    await qc.invalidateQueries({ queryKey: ['documents'] })
    await qc.invalidateQueries({ queryKey: ['health'] })
    await qc.invalidateQueries({ queryKey: ['spaces'] })
  }

  async function uploadFiles(files: FileList | null) {
    if (!files?.length) return
    setAddBusy(true)
    const list = Array.from(files)
    let ok = 0
    const failed: string[] = []
    for (const file of list) {
      setAddMsg(`上传中（${ok + failed.length + 1}/${list.length}）：${file.name}…`)
      try {
        const form = new FormData()
        form.append('file', file)
        const resp = await fetch(API_BASE + '/documents/upload', { method: 'POST', body: form })
        const data = await resp.json().catch(() => ({}))
        if (!resp.ok) throw new Error(data.detail || `HTTP ${resp.status}`)
        ok++
      } catch (e) { failed.push(`${file.name}：${(e as Error).message}`) }
    }
    setAddMsg(`上传完成：成功 ${ok}，失败 ${failed.length}${failed.length ? '；' + failed.join('；') : ''}`)
    setAddBusy(false)
    await afterAdd()
  }

  async function addPage() {
    const url = pageUrl.trim()
    if (!url) { setAddMsg('请输入网页 URL'); return }
    setAddBusy(true); setAddMsg('抓取网页正文中…')
    try {
      const data = await apiSend<{ duplicate?: boolean; title?: string; document_id?: number }>('/documents/from-url', 'POST', { url })
      setAddMsg(data.duplicate ? `重复内容，已跳过（${data.title || ''}）` : `已收录：${data.title || url}`)
      setPageUrl('')
      await afterAdd()
    } catch (e) { setAddMsg('收录失败：' + (e as Error).message) } finally { setAddBusy(false) }
  }

  async function addVideo() {
    const url = videoUrl.trim()
    if (!url) { setAddMsg('请输入视频 URL'); return }
    setAddBusy(true); setAddMsg('抓取视频字幕中（可能几十秒）…')
    try {
      const data = await apiSend<{ title?: string; document_id?: number }>('/videos/ingest', 'POST', { url })
      setAddMsg(`已添加视频：${data.title || url}`)
      setVideoUrl('')
      await afterAdd()
    } catch (e) { setAddMsg('添加失败：' + (e as Error).message) } finally { setAddBusy(false) }
  }

  const h = healthQuery.data
  const isFetching = docsQuery.isFetching || healthQuery.isFetching

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-line bg-surface px-6">
        <div className="min-w-0">
          <div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / 知识库</div>
          <h1 className="text-[17px] font-semibold tracking-tight">知识库</h1>
        </div>
        <div className="flex items-center gap-2 text-[11px] text-muted">
          {h ? (
            <>
              <span className="hidden rounded-full bg-muted-bg px-2.5 py-1 md:inline-flex">文档 {h.documents}</span>
              <span className="hidden rounded-full bg-muted-bg px-2.5 py-1 lg:inline-flex">片段 {h.chunks}</span>
              {h.missing_vectors > 0 && (
                <span className="inline-flex items-center gap-1 rounded-full bg-warning-soft px-2.5 py-1 text-warning">
                  <AlertCircle className="h-3 w-3" />缺向量 {h.missing_vectors}
                </span>
              )}
            </>
          ) : (
            <Skeleton className="h-6 w-28" />
          )}
          <Button variant="ghost" size="icon" title="刷新" onClick={refreshAll}>
            <RefreshCw className={cn('h-4 w-4', isFetching && 'animate-spin')} />
          </Button>
        </div>
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-[208px_minmax(310px,0.9fr)_minmax(420px,1.35fr)]">
        <aside className="flex min-h-0 flex-col border-r border-line bg-surface">
          <div className="px-3 pb-2 pt-4 text-[10px] font-semibold uppercase tracking-[0.16em] text-muted/80">
            知识空间
          </div>
          <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto px-2">
            <SpaceButton
              active={spaceParam === 'all'}
              icon={LibraryBig}
              label="全部知识"
              count={h?.documents ?? docsQuery.data?.total}
              onClick={() => updateParams({ space: null, doc: null })}
            />
            <SpaceButton
              active={spaceParam === '0'}
              icon={Layers}
              label="未分组"
              count={spacesQuery.data?.ungrouped}
              onClick={() => updateParams({ space: '0', doc: null })}
            />
            {spacesQuery.isLoading && (
              <div className="space-y-2 px-2 py-2">
                <Skeleton className="h-7 w-full" />
                <Skeleton className="h-7 w-4/5" />
              </div>
            )}
            {spaces.map((s) => (
              <SpaceButton
                key={s.id}
                active={spaceParam === String(s.id)}
                label={s.name}
                count={s.document_count}
                onClick={() => updateParams({ space: String(s.id), doc: null })}
              />
            ))}
            {spacesQuery.isError && (
              <div className="px-2 py-2 text-[11px] text-danger">空间加载失败</div>
            )}
          </div>

          <div className="border-t border-line p-3">
            <a
              href="../library.html#kb-advanced-panel"
              className="group block rounded-xl border border-line bg-muted-bg/50 p-3 transition-colors hover:border-accent/30 hover:bg-accent-soft/40"
            >
              <div className="flex items-center gap-2 text-xs font-medium">
                <Database className="h-3.5 w-3.5 text-accent" />
                数据源 → 知识库
              </div>
              <div className="mt-1 text-[11px] leading-4 text-muted">
                定时同步 · 自动解析 · 可检索
              </div>
              <div className="mt-2 inline-flex items-center gap-1 text-[11px] text-accent">
                管理数据源 <ChevronRight className="h-3 w-3 transition-transform group-hover:translate-x-0.5" />
              </div>
            </a>
          </div>
        </aside>

        <section className="flex min-h-0 flex-col border-r border-line bg-surface">
          <div className="space-y-2.5 border-b border-line px-3.5 pb-3.5 pt-4">
            <div className="flex items-center justify-between">
              <div className="flex items-baseline gap-1.5">
                <h2 className="text-sm font-semibold">文档</h2>
                <span className="text-[11px] text-muted">{docsQuery.data?.total ?? '—'} 篇</span>
              </div>
              <span className="text-[11px] text-muted">点击查看详情</span>
            </div>
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted" />
              <Input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索标题 / 摘要 / 正文…"
                className="pl-8"
              />
            </div>
            <select
              value={status}
              onChange={(e) => updateParams({ status: e.target.value || null, doc: null })}
              className="h-8 w-full rounded-lg border border-line bg-surface px-2.5 text-xs text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/20"
            >
              <option value="">全部状态</option>
              <option value="active">已收录</option>
              <option value="pending">待分类</option>
              <option value="skipped">已跳过</option>
            </select>
            <TagBar activeTag={tagParam} onSelect={(tag) => updateParams({ tag: tag || null, doc: null })} />
          </div>

          <div className="border-b border-line px-3.5 py-2.5">
            <button
              type="button"
              onClick={() => setShowAdd((v) => !v)}
              className="flex w-full items-center justify-between text-[11px] text-muted hover:text-ink"
            >
              <span>＋ 添加内容（上传 / 网页 / 视频）</span>
              <span className="text-accent">{showAdd ? '收起' : '展开'}</span>
            </button>
            {showAdd && (
              <div className="mt-2.5 space-y-2 rounded-xl border border-line bg-canvas/50 p-2.5">
                <label className="flex cursor-pointer items-center justify-center gap-1.5 rounded-lg border border-dashed border-line bg-surface px-2 py-1.5 text-[11.5px] text-accent hover:bg-accent-soft">
                  <Upload className="h-3.5 w-3.5" />上传文档（可多选）
                  <input type="file" multiple accept=".txt,.md,.pdf,.docx,.srt,.vtt,.html,.htm" className="hidden" disabled={addBusy}
                    onChange={(e) => { void uploadFiles(e.target.files); e.target.value = '' }} />
                </label>
                <div className="flex gap-1.5">
                  <input value={pageUrl} onChange={(e) => setPageUrl(e.target.value)} placeholder="网页 URL" className="min-w-0 flex-1 rounded-lg border border-line bg-surface px-2 py-1.5 text-[11px]" />
                  <Button variant="outline" size="sm" disabled={addBusy} onClick={() => void addPage()}>收录网页</Button>
                </div>
                <div className="flex gap-1.5">
                  <input value={videoUrl} onChange={(e) => setVideoUrl(e.target.value)} placeholder="视频 URL（yt-dlp）" className="min-w-0 flex-1 rounded-lg border border-line bg-surface px-2 py-1.5 text-[11px]" />
                  <Button variant="outline" size="sm" disabled={addBusy} onClick={() => void addVideo()}>添加视频</Button>
                </div>
                {addMsg && <div className="text-[10.5px] leading-4 text-muted">{addMsg}</div>}
              </div>
            )}
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto p-2">
            {docsQuery.isLoading && (
              <div className="space-y-2 p-1">
                {Array.from({ length: 6 }).map((_, i) => (
                  <div key={i} className="rounded-xl border border-line p-3">
                    <Skeleton className="h-3.5 w-4/5" />
                    <Skeleton className="mt-2 h-3 w-full" />
                    <Skeleton className="mt-2 h-2.5 w-2/3" />
                  </div>
                ))}
              </div>
            )}
            {docsQuery.isError && (
              <div className="m-2 rounded-xl border border-danger/20 bg-danger-soft p-3 text-xs text-danger">
                加载文档失败：{String(docsQuery.error)}
                <button className="ml-2 underline" onClick={() => void docsQuery.refetch()}>重试</button>
              </div>
            )}
            {!docsQuery.isLoading && !docsQuery.isError && documents.length === 0 && (
              <EmptyState
                icon={Inbox}
                title="没有符合条件的文档"
                description="换个搜索词、状态或知识空间；也可以去添加内容 / 接入数据源。"
              />
            )}
            {documents.map((doc) => (
              <DocumentListItem
                key={doc.id}
                doc={doc}
                selected={selectedDocId === doc.id}
                onClick={() => updateParams({ doc: String(doc.id) })}
                picked={picked.includes(doc.id)}
                onToggle={() => setPicked((prev) => prev.includes(doc.id) ? prev.filter((x) => x !== doc.id) : [...prev, doc.id])}
              />
            ))}
          </div>
          {picked.length > 0 && (
            <div className="flex shrink-0 items-center gap-2 border-t border-line bg-surface px-3 py-2.5 text-[11.5px]">
              <span className="text-muted">已选 {picked.length} 篇</span>
              <Button size="sm" className="ml-auto" onClick={() => navigate(`/chat?docs=${picked.join(',')}`)}>
                向这些文档提问
              </Button>
              <button className="text-[11px] text-muted hover:text-ink" onClick={() => setPicked([])}>清空</button>
            </div>
          )}
        </section>

        <section className="min-h-0 bg-surface">
          {selectedDocId === null ? (
            <EmptyState
              icon={BookOpen}
              title="选择一篇文档，开始阅读"
              description="右侧会显示 AI 笔记、原文与分块；后续也会在这里接入单篇问答和更新监视。"
            />
          ) : detailQuery.isLoading ? (
            <div className="space-y-4 p-6">
              <Skeleton className="h-7 w-3/4" />
              <Skeleton className="h-4 w-1/2" />
              <Skeleton className="h-32 w-full" />
            </div>
          ) : detailQuery.isError ? (
            <EmptyState
              icon={AlertCircle}
              title="文档详情加载失败"
              description={String(detailQuery.error)}
            />
          ) : detailQuery.data ? (
            <DocumentDetailPanel
              detail={detailQuery.data}
              chunks={chunksQuery.data}
              chunksLoading={chunksQuery.isLoading}
              chunksError={chunksQuery.isError ? String(chunksQuery.error) : null}
              onReload={() => {
                void detailQuery.refetch()
                void chunksQuery.refetch()
              }}
              onDeleted={() => {
                updateParams({ doc: null })
                void qc.invalidateQueries({ queryKey: ['documents'] })
                void qc.invalidateQueries({ queryKey: ['health'] })
              }}
              onOpenDoc={(id) => updateParams({ doc: String(id) })}
            />
          ) : null}
        </section>
      </div>
    </div>
  )
}

function SpaceButton({
  active,
  label,
  count,
  icon: Icon,
  onClick,
}: {
  active: boolean
  label: string
  count?: number
  icon?: React.ComponentType<{ className?: string }>
  onClick: () => void
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        'flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[12.5px] transition-colors',
        active ? 'bg-accent-soft font-medium text-accent' : 'text-muted hover:bg-muted-bg hover:text-ink',
      )}
    >
      {Icon && <Icon className="h-3.5 w-3.5 shrink-0" />}
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {count !== undefined && <span className="text-[11px] tabular-nums opacity-70">{count}</span>}
    </button>
  )
}

function DocumentListItem({
  doc,
  selected,
  onClick,
  picked,
  onToggle,
}: {
  doc: DocumentSummary
  selected: boolean
  onClick: () => void
  picked: boolean
  onToggle: () => void
}) {
  const meta = statusMeta(doc.status)
  return (
    <div className="relative mb-1.5">
      <input type="checkbox" checked={picked} onChange={onToggle} aria-label={`选择文档 ${doc.title || doc.id} 用于提问`} className="absolute left-2.5 top-3.5 z-10 h-3 w-3 accent-[var(--color-accent)]" />
      <button
        type="button"
        onClick={onClick}
        className={cn(
          'block w-full rounded-xl border py-3 pl-7 pr-3 text-left transition-all',
          selected
            ? 'border-accent/35 bg-accent-soft/70 shadow-[inset_2px_0_0_0_var(--color-accent)]'
            : 'border-transparent hover:border-line hover:bg-muted-bg/70',
        )}
      >
        <div className="flex items-start gap-2.5">
          <FileText className={cn('mt-0.5 h-3.5 w-3.5 shrink-0', selected ? 'text-accent' : 'text-muted/70')} />
        <div className="min-w-0 flex-1">
          <div className="line-clamp-2 text-[13px] font-medium leading-5 text-ink">
            {doc.title || '（无标题）'}
          </div>
          {doc.tldr && (
            <div className="mt-1 line-clamp-2 text-[11.5px] leading-[1.55] text-muted">{doc.tldr}</div>
          )}
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            <Badge variant={meta.variant}>{meta.label}</Badge>
            <span className="inline-flex items-center gap-0.5 text-[10.5px] text-muted/80">
              <Hash className="h-2.5 w-2.5" />{doc.chunk_count ?? 0}
            </span>
            {doc.domain && <span className="text-[10.5px] text-muted/80">{doc.domain}</span>}
            {(doc.tags ?? []).slice(0, 2).map((tag) => (
              <span key={tag} className="rounded bg-muted-bg px-1.5 py-0.5 text-[10px] text-muted">{tag}</span>
            ))}
          </div>
        </div>
        </div>
      </button>
    </div>
  )
}

function DocumentDetailPanel({
  detail,
  chunks,
  chunksLoading,
  chunksError,
  onReload,
  onDeleted,
  onOpenDoc,
}: {
  detail: DocumentDetail
  chunks?: import('../api/types').ChunksResponse
  chunksLoading: boolean
  chunksError: string | null
  onReload: () => void
  onDeleted: () => void
  onOpenDoc: (id: number) => void
}) {
  const [actionMsg, setActionMsg] = useState('')
  const meta = statusMeta(detail.status)
  const note = detail.note
  async function reanalyze() {
    setActionMsg('已提交，正在重新生成笔记…')
    try { await apiSend(`/documents/${detail.id}/reanalyze`, 'POST') }
    catch (e) { setActionMsg('提交失败：' + (e as Error).message) }
  }
  async function removeDoc() {
    if (!confirm(`删除「${detail.title || detail.filename || '这篇文档'}」？`)) return
    setActionMsg('删除中…')
    try {
      await apiSend(`/documents/${detail.id}`, 'DELETE')
      onDeleted()
    } catch (e) { setActionMsg('删除失败：' + (e as Error).message) }
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="border-b border-line px-5 pb-3.5 pt-4">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 className="text-[18px] font-semibold leading-7 tracking-tight text-ink">
              {detail.title || detail.filename || '（无标题）'}
            </h2>
            <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px] text-muted">
              <Badge variant={meta.variant}>{meta.label}</Badge>
              <span>{detail.chunk_count ?? 0} 个片段</span>
              <span>·</span>
              <span>{formatDateTime(detail.created_at)}</span>
              {detail.space_id === 0 && <><span>·</span><span>未分组</span></>}
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <Button variant="ghost" size="icon" title="重新生成笔记" onClick={() => void reanalyze()}>
              <Wand2 className="h-3.5 w-3.5" />
            </Button>
            {detail.source_url && (
              <a
                href={detail.source_url}
                target="_blank"
                rel="noreferrer"
                title="打开原文链接"
                className="inline-flex h-8 w-8 items-center justify-center rounded-lg text-muted transition-colors hover:bg-muted-bg hover:text-ink"
              >
                <ExternalLink className="h-3.5 w-3.5" />
              </a>
            )}
            <Button variant="ghost" size="icon" title="重新加载详情" onClick={onReload}>
              <RefreshCw className="h-3.5 w-3.5" />
            </Button>
            <Button variant="ghost" size="icon" title="删除这篇" onClick={() => void removeDoc()}>
              <Trash2 className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
        <WatchControl detail={detail} />
        {actionMsg && <div className="mt-2 text-[10.5px] text-muted">{actionMsg}</div>}
        {(detail.tags ?? []).length > 0 && (
          <div className="mt-2 flex flex-wrap gap-1.5">
            {(detail.tags ?? []).map((tag) => (
              <span key={tag} className="rounded-md bg-muted-bg px-1.5 py-0.5 text-[10.5px] text-muted">{tag}</span>
            ))}
          </div>
        )}
      </div>

      <Tabs.Root defaultValue="note" className="flex min-h-0 flex-1 flex-col">
        <Tabs.List className="flex shrink-0 gap-5 border-b border-line px-5">
          {[
            ['note', '笔记'],
            ['content', '原文'],
            ['chunks', '分块'],
          ].map(([value, label]) => (
            <Tabs.Trigger
              key={value}
              value={value}
              className="border-b-2 border-transparent pb-2.5 pt-2.5 text-xs font-medium text-muted transition-colors data-[state=active]:border-accent data-[state=active]:text-ink"
            >
              {label}
              {value === 'chunks' && (
                <span className="ml-1.5 text-[10px] text-muted/70">{detail.chunk_count ?? 0}</span>
              )}
            </Tabs.Trigger>
          ))}
        </Tabs.List>

        <Tabs.Content value="note" className="min-h-0 flex-1 overflow-y-auto px-5 py-4 focus:outline-none">
          <NoteView note={note} detail={detail} onReload={onReload} />
          <RelatedDocs documentId={detail.id} onOpen={onOpenDoc} />
        </Tabs.Content>
        <Tabs.Content value="content" className="min-h-0 flex-1 overflow-y-auto px-5 py-4 focus:outline-none">
          {detail.content ? (
            <MarkdownContent>{detail.content}</MarkdownContent>
          ) : (
            <EmptyState icon={FileText} title="这篇没有原文内容" />
          )}
        </Tabs.Content>
        <Tabs.Content value="chunks" className="min-h-0 flex-1 overflow-y-auto px-5 py-4 focus:outline-none">
          {chunksLoading && <div className="space-y-2"><Skeleton className="h-20 w-full" /><Skeleton className="h-20 w-full" /></div>}
          {chunksError && <div className="text-xs text-danger">分块加载失败：{chunksError}</div>}
          {!chunksLoading && !chunksError && chunks && chunks.chunks.length === 0 && (
            <EmptyState icon={Hash} title="这篇还没有分块" description="如果是解析失败或空文档，可以在操作里重试。" />
          )}
          {chunks && chunks.chunks.map((chunk) => (
            <div key={chunk.chunk_index} className="mb-2 rounded-xl border border-line bg-canvas/50 p-3.5">
              <div className="mb-1.5 flex items-center gap-2 text-[11px] text-muted">
                <span className="font-medium text-ink/80">分块 #{chunk.chunk_index + 1}</span>
                <span>{chunk.content.length} 字</span>
                {chunk.vector_status && chunk.vector_status !== 'ok' && (
                  <Badge variant="warning">{chunk.vector_status}</Badge>
                )}
              </div>
              <div className="whitespace-pre-wrap break-words text-[12.5px] leading-6 text-ink/85">
                {chunk.content}
              </div>
            </div>
          ))}
        </Tabs.Content>
      </Tabs.Root>
    </div>
  )
}

function NoteView({ note, detail, onReload }: { note?: DocumentDetail['note']; detail: DocumentDetail; onReload: () => void }) {
  const [editing, setEditing] = useState(false)
  const [tldr, setTldr] = useState(note?.tldr || '')
  const [problem, setProblem] = useState(note?.problem || '')
  const [points, setPoints] = useState((note?.points || []).join('\n'))
  const [lecture, setLecture] = useState(note?.lecture || '')
  const [tags, setTags] = useState((detail.tags || []).join(', '))
  const [msg, setMsg] = useState('')
  async function save() {
    setMsg('保存中…')
    try {
      await apiSend(`/documents/${detail.id}/note`, 'PATCH', {
        tldr: tldr.trim(), problem: problem.trim(),
        points: points.split('\n').map((s) => s.trim()).filter(Boolean),
        lecture: lecture.trim(), tags: tags.split(/[,，]/).map((s) => s.trim()).filter(Boolean),
      })
      setMsg('已保存')
      setEditing(false)
      onReload()
    } catch (e) { setMsg('保存失败：' + (e as Error).message) }
  }
  if (editing) {
    return (
      <div className="space-y-3">
        <div className="text-xs font-semibold text-muted">编辑笔记</div>
        <label className="block text-[11px] text-muted">一句话（tldr）
          <input value={tldr} onChange={(e) => setTldr(e.target.value)} className="mt-1 block w-full rounded-lg border border-line px-2.5 py-1.5 text-xs text-ink" />
        </label>
        <label className="block text-[11px] text-muted">解决的问题
          <input value={problem} onChange={(e) => setProblem(e.target.value)} className="mt-1 block w-full rounded-lg border border-line px-2.5 py-1.5 text-xs text-ink" />
        </label>
        <label className="block text-[11px] text-muted">核心知识点（每行一条）
          <textarea value={points} onChange={(e) => setPoints(e.target.value)} rows={4} className="mt-1 block w-full rounded-lg border border-line px-2.5 py-1.5 text-xs text-ink" />
        </label>
        <label className="block text-[11px] text-muted">讲解
          <textarea value={lecture} onChange={(e) => setLecture(e.target.value)} rows={5} className="mt-1 block w-full rounded-lg border border-line px-2.5 py-1.5 text-xs text-ink" />
        </label>
        <label className="block text-[11px] text-muted">标签（逗号分隔）
          <input value={tags} onChange={(e) => setTags(e.target.value)} className="mt-1 block w-full rounded-lg border border-line px-2.5 py-1.5 text-xs text-ink" />
        </label>
        <div className="flex items-center gap-2">
          <Button size="sm" onClick={() => void save()}>保存笔记</Button>
          <Button size="sm" variant="ghost" onClick={() => { setEditing(false); setMsg('') }}>取消</Button>
          {msg && <span className="text-[11px] text-muted">{msg}</span>}
        </div>
      </div>
    )
  }
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div className="text-xs font-semibold text-muted">AI 笔记</div>
        <Button size="sm" variant="outline" onClick={() => setEditing(true)}>{note ? '编辑笔记' : '添加笔记'}</Button>
      </div>
      {!note ? (
        <EmptyState icon={Sparkles} title="这篇还没有 AI 笔记" description={detail.summary || '点「添加笔记」手动写，或去旧版知识库点「重新生成笔记」。'} />
      ) : (
        <>
          {note.tldr && <div className="rounded-xl border border-accent/15 bg-accent-soft/60 px-4 py-3 text-[13px] leading-6 text-ink"><span className="mr-1.5 text-accent">✦</span>{note.tldr}</div>}
          {note.problem && <section><h3 className="mb-1.5 text-xs font-semibold text-muted">解决的问题</h3><p className="text-[13px] leading-6 text-ink/85">{note.problem}</p></section>}
          {note.points && note.points.length > 0 && <section><h3 className="mb-2 text-xs font-semibold text-muted">核心知识点</h3><ul className="space-y-1.5">{note.points.map((point, index) => <li key={index} className="flex gap-2 text-[13px] leading-6 text-ink/85"><span className="mt-[9px] h-1 w-1 shrink-0 rounded-full bg-accent/70" /><span>{point}</span></li>)}</ul></section>}
          {note.lecture && <section><h3 className="mb-2 text-xs font-semibold text-muted">讲解</h3><MarkdownContent>{note.lecture}</MarkdownContent></section>}
        </>
      )}
      {msg && <div className="text-[11px] text-muted">{msg}</div>}
    </div>
  )
}

interface DocWatch { id: number; enabled?: boolean | number; interval_minutes?: number; next_sync_at?: string; last_error?: string }

function WatchControl({ detail }: { detail: DocumentDetail }) {
  const qc = useQueryClient()
  const enabled = Boolean(detail.source_url)
  const q = useQuery({
    queryKey: ['doc-watch', detail.id],
    queryFn: () => apiGet<{ watch: DocWatch | null }>(`/documents/${detail.id}/watch`),
    enabled,
  })
  if (!enabled) return null
  const watch = q.data?.watch
  async function start() {
    await apiSend(`/documents/${detail.id}/watch`, 'POST', { interval_minutes: 30 })
    await qc.invalidateQueries({ queryKey: ['doc-watch', detail.id] })
    await qc.invalidateQueries({ queryKey: ['health'] })
  }
  async function stop() {
    if (!watch) return
    await apiSend(`/watches/${watch.id}`, 'DELETE')
    await qc.invalidateQueries({ queryKey: ['doc-watch', detail.id] })
    await qc.invalidateQueries({ queryKey: ['health'] })
  }
  return (
    <div className="mt-2 flex items-center gap-2 text-[10.5px] text-muted">
      <span>更新监视：</span>
      {watch ? <><Badge variant="success">已开启 · 每 {watch.interval_minutes} 分钟</Badge><button className="text-accent" onClick={() => void stop()}>停止</button></> : <><span>未开启</span><button className="text-accent" onClick={() => void start()}>开启 30 分钟监视</button></>}
    </div>
  )
}

function RelatedDocs({ documentId, onOpen }: { documentId: number; onOpen: (id: number) => void }) {
  const q = useQuery({
    queryKey: ['related', documentId],
    queryFn: () => apiGet<{ related: Array<{ document_id: number; title?: string; score?: number }> }>(`/documents/${documentId}/related?top_k=5`),
  })
  return (
    <section className="mt-5 border-t border-line pt-4">
      <div className="mb-2 text-xs font-semibold text-muted">相关文档</div>
      {q.isLoading && <div className="text-[11px] text-muted">查找中…</div>}
      {!q.isLoading && !q.data?.related?.length && <div className="text-[11px] text-muted">暂无相关文档。</div>}
      {q.data?.related?.map((item) => (
        <button key={item.document_id} onClick={() => onOpen(item.document_id)} className="mb-1 flex w-full items-center justify-between rounded-lg px-2 py-1.5 text-left text-[11.5px] text-muted hover:bg-muted-bg hover:text-ink">
          <span className="truncate">{item.title || `文档 #${item.document_id}`}</span>
          <span className="ml-2 shrink-0 text-[10px] text-accent">查看</span>
        </button>
      ))}
    </section>
  )
}


function TagBar({ activeTag, onSelect }: { activeTag: string; onSelect: (tag: string) => void }) {
  const qc = useQueryClient()
  const q = useQuery({
    queryKey: ['tags'],
    queryFn: () => apiGet<{ total: number; tags: Array<{ tag: string; count: number }> }>('/tags?limit=100'),
  })
  const [oldTag, setOldTag] = useState('')
  const [newTag, setNewTag] = useState('')
  const [delTag, setDelTag] = useState('')
  const [msg, setMsg] = useState('')
  async function reload() {
    await qc.invalidateQueries({ queryKey: ['tags'] })
    await qc.invalidateQueries({ queryKey: ['documents'] })
  }
  async function rename() {
    if (!oldTag.trim() || !newTag.trim()) { setMsg('请填旧标签和新标签'); return }
    try {
      const res = await apiSend<{ old?: string; new?: string; affected?: number }>('/tags/rename', 'POST', { old: oldTag.trim(), new: newTag.trim() })
      setMsg(`已重命名：${res.old} → ${res.new}（影响 ${res.affected ?? 0} 篇）`)
      setOldTag(''); setNewTag(''); await reload()
    } catch (e) { setMsg('失败：' + (e as Error).message) }
  }
  async function removeTag() {
    if (!delTag.trim() || !confirm(`从所有文档移除标签「${delTag.trim()}」？`)) return
    try {
      const res = await apiSend<{ tag?: string; affected?: number }>('/tags/delete', 'POST', { tag: delTag.trim() })
      setMsg(`已删除标签：${res.tag}（影响 ${res.affected ?? 0} 篇）`)
      setDelTag(''); await reload()
    } catch (e) { setMsg('失败：' + (e as Error).message) }
  }
  return (
    <div className="mt-2">
      <div className="flex flex-wrap gap-1">
        {(q.data?.tags ?? []).slice(0, 18).map((item) => (
          <button key={item.tag} type="button" onClick={() => onSelect(activeTag === item.tag ? '' : item.tag)}
            className={activeTag === item.tag ? 'rounded-full bg-accent-soft px-2 py-0.5 text-[10.5px] font-medium text-accent' : 'rounded-full bg-muted-bg px-2 py-0.5 text-[10.5px] text-muted hover:text-ink'}>
            {item.tag} {item.count}
          </button>
        ))}
      </div>
      <details className="mt-1.5 text-[10.5px] text-muted">
        <summary className="cursor-pointer select-none">管理标签（{q.data?.total ?? 0}）</summary>
        <div className="mt-2 space-y-1.5 rounded-lg bg-canvas/60 p-2">
          <div className="flex gap-1"><input value={oldTag} onChange={(e) => setOldTag(e.target.value)} placeholder="旧标签" className="min-w-0 flex-1 rounded border border-line px-1.5 py-1" /><input value={newTag} onChange={(e) => setNewTag(e.target.value)} placeholder="新标签" className="min-w-0 flex-1 rounded border border-line px-1.5 py-1" /><button className="shrink-0 text-accent" onClick={() => void rename()}>重命名</button></div>
          <div className="flex gap-1"><input value={delTag} onChange={(e) => setDelTag(e.target.value)} placeholder="要删除的标签" className="min-w-0 flex-1 rounded border border-line px-1.5 py-1" /><button className="shrink-0 text-danger" onClick={() => void removeTag()}>删除</button></div>
          {msg && <div className="leading-4">{msg}</div>}
        </div>
      </details>
    </div>
  )
}
