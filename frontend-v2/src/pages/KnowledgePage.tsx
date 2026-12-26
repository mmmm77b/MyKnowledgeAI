import { useDeferredValue, useEffect, useMemo, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  AlertCircle,
  BookOpen,
  ChevronRight,
  Database,
  Inbox,
  Layers,
  LibraryBig,
  RefreshCw,
  Search,
  Upload,
} from 'lucide-react'
import {
  apiSend,
  apiUpload,
  fetchChunks,
  fetchDocument,
  fetchDocuments,
  fetchHealth,
  fetchSpaces,
} from '../api/client'
import { cn } from '../lib/utils'
import {
  Button,
  EmptyState,
  Input,
  Skeleton,
} from '../components/ui'
import { DocumentDetailPanel, DocumentListItem, SpaceButton, TagBar } from './knowledge/components'
import { SpaceManagerDialog } from './knowledge/SpaceManagerDialog'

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
  const [showSpaceManager, setShowSpaceManager] = useState(false)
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
  const allSpaces = spacesQuery.data?.spaces ?? []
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
        await apiUpload('/documents/upload', form)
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
          <div className="flex items-center justify-between px-3 pb-2 pt-3">
            <span className="text-[10px] font-semibold uppercase tracking-[0.16em] text-muted/80">知识空间</span>
            <button
              type="button"
              onClick={() => setShowSpaceManager(true)}
              className="rounded-md px-1.5 py-1 text-[11px] text-muted transition-colors hover:bg-muted-bg hover:text-accent"
            >
              管理
            </button>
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
      <SpaceManagerDialog
        open={showSpaceManager}
        onClose={() => setShowSpaceManager(false)}
        spaces={allSpaces}
        onSpaceUnavailable={(id) => {
          if (spaceParam === String(id)) updateParams({ space: null, doc: null })
        }}
      />
    </div>
  )
}
