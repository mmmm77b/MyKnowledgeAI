import { useState, type ComponentType } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import * as Tabs from '@radix-ui/react-tabs'
import {
  ExternalLink,
  FileText,
  Hash,
  RefreshCw,
  Sparkles,
  Trash2,
  Wand2,
} from 'lucide-react'
import { apiGet, apiSend, fetchSpaces } from '../../api/client'
import type { ChunksResponse, DocumentDetail, DocumentSummary } from '../../api/types'
import { cn, formatDateTime } from '../../lib/utils'
import { Badge, Button, EmptyState, MarkdownContent, Skeleton } from '../../components/ui'
import { statusMeta } from './status'

export function SpaceButton({
  active,
  label,
  count,
  icon: Icon,
  onClick,
}: {
  active: boolean
  label: string
  count?: number
  icon?: ComponentType<{ className?: string }>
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

export function DocumentListItem({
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
      <input
        type="checkbox"
        checked={picked}
        onChange={onToggle}
        aria-label={`选择文档 ${doc.title || doc.id} 用于提问`}
        className="absolute left-2.5 top-3.5 z-10 h-3 w-3 accent-[var(--color-accent)]"
      />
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

export function DocumentDetailPanel({
  detail,
  chunks,
  chunksLoading,
  chunksError,
  onReload,
  onDeleted,
  onOpenDoc,
}: {
  detail: DocumentDetail
  chunks?: ChunksResponse
  chunksLoading: boolean
  chunksError: string | null
  onReload: () => void
  onDeleted: () => void
  onOpenDoc: (id: number) => void
}) {
  const [actionMsg, setActionMsg] = useState('')
  const [spaceMsg, setSpaceMsg] = useState('')
  const [spaceBusy, setSpaceBusy] = useState(false)
  const qc = useQueryClient()
  const meta = statusMeta(detail.status)
  const note = detail.note
  const spacesQuery = useQuery({
    queryKey: ['spaces'],
    queryFn: fetchSpaces,
    staleTime: 30_000,
  })
  const allSpaces = spacesQuery.data?.spaces ?? []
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
  async function changeSpace(value: string) {
    const spaceId = Number(value)
    setSpaceBusy(true)
    setSpaceMsg('')
    try {
      await apiSend(`/documents/${detail.id}/space`, 'PATCH', { space_id: spaceId })
      await qc.invalidateQueries({ queryKey: ['document', detail.id] })
      await qc.invalidateQueries({ queryKey: ['documents'] })
      await qc.invalidateQueries({ queryKey: ['spaces'] })
      await qc.invalidateQueries({ queryKey: ['health'] })
      setSpaceMsg('所属空间已更新')
    } catch (e) {
      setSpaceMsg('移动失败：' + (e as Error).message)
    } finally {
      setSpaceBusy(false)
    }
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
              <span>·</span>
              <label className="inline-flex items-center gap-1">
                <span>空间</span>
                <select
                  aria-label="所属知识空间"
                  value={String(detail.space_id ?? 0)}
                  onChange={(event) => void changeSpace(event.target.value)}
                  disabled={spaceBusy}
                  className="h-6 max-w-36 rounded-md border border-line bg-surface px-1.5 text-[11px] text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/20 disabled:opacity-60"
                >
                  <option value="0">未分组</option>
                  {allSpaces.map((space) => (
                    <option key={space.id} value={space.id}>
                      {space.name}{space.archived ? '（已归档）' : ''}
                    </option>
                  ))}
                </select>
              </label>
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
        {spaceMsg && <div role="status" className="mt-2 text-[11px] text-muted">{spaceMsg}</div>}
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

export function TagBar({ activeTag, onSelect }: { activeTag: string; onSelect: (tag: string) => void }) {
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
