import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { MessageSquarePlus, Send, Square, Trash2 } from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { apiFetch, apiGet, apiSend, ensureOk } from '../api/client'
import { cn } from '../lib/utils'
import { Button, EmptyState, MarkdownContent, Skeleton } from '../components/ui'
import { ConfirmDialog } from '../components/Dialog'

interface SessionItem { id: number; title: string; n?: number; created_at?: string }
interface SourceItem { n?: number; title?: string; snippet?: string; content?: string; document_id?: number }
interface ChatMessage { role: 'user' | 'assistant'; content: string; sources?: SourceItem[] }
interface LiveMessage { question: string; answer: string; sources: SourceItem[]; busy: boolean }

export function ChatPage() {
  const qc = useQueryClient()
  const [searchParams] = useSearchParams()
  const docIds = (searchParams.get('docs') || '').split(',').map(Number).filter((n) => Number.isFinite(n) && n > 0)
  const [sessionId, setSessionId] = useState<number | null>(null)
  const [input, setInput] = useState('')
  const [live, setLive] = useState<LiveMessage | null>(null)
  const [error, setError] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const controllerRef = useRef<AbortController | null>(null)

  const sessionsQuery = useQuery({
    queryKey: ['sessions'],
    queryFn: () => apiGet<{ sessions: SessionItem[] }>('/sessions'),
  })
  const messagesQuery = useQuery({
    queryKey: ['messages', sessionId],
    queryFn: () => apiGet<{ messages: ChatMessage[] }>(`/sessions/${sessionId}/messages`),
    enabled: sessionId !== null,
  })

  useEffect(() => {
    if (sessionId === null && sessionsQuery.data?.sessions?.length) {
      setSessionId(sessionsQuery.data.sessions[0].id)
    }
  }, [sessionsQuery.data, sessionId])

  const messages = useMemo(() => messagesQuery.data?.messages ?? [], [messagesQuery.data])

  async function send() {
    const question = input.trim()
    if (!question || live?.busy) return
    setError('')
    setInput('')
    let sid = sessionId
    try {
      if (sid === null) {
        const created = await apiSend<{ id: number }>('/sessions', 'POST', { title: question.slice(0, 40) })
        sid = created.id
        setSessionId(sid)
        void qc.invalidateQueries({ queryKey: ['sessions'] })
      }
      const controller = new AbortController()
      controllerRef.current = controller
      setLive({ question, answer: '', sources: [], busy: true })
      const resp = await apiFetch('/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question, top_k: 3, think: false, session_id: sid, published_within_hours: 0,
          ...(docIds.length ? { document_ids: docIds } : {}),
        }),
        signal: controller.signal,
      })
      await ensureOk(resp, '问答请求失败')
      if (!resp.body) throw new Error('问答响应为空')
      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      while (true) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const chunks = buffer.split('\n\n')
        buffer = chunks.pop() ?? ''
        for (const chunk of chunks) {
          const line = chunk.split('\n').find((l) => l.startsWith('data:'))
          if (!line) continue
          let event: { type: string; text?: string; sources?: SourceItem[]; message?: string }
          try { event = JSON.parse(line.slice(5).trim()) } catch { continue }
          if (event.type === 'sources') {
            setLive((prev) => prev ? { ...prev, sources: event.sources ?? [] } : prev)
          } else if (event.type === 'token') {
            setLive((prev) => prev ? { ...prev, answer: prev.answer + (event.text ?? '') } : prev)
          } else if (event.type === 'error') {
            throw new Error(event.message || '模型回答失败')
          }
        }
      }
      await qc.invalidateQueries({ queryKey: ['messages', sid] })
      await qc.invalidateQueries({ queryKey: ['sessions'] })
      setLive(null)
    } catch (e) {
      if ((e as Error).name === 'AbortError') {
        await qc.invalidateQueries({ queryKey: ['messages', sid] })
        setLive(null)
        return
      }
      setError((e as Error).message)
      setLive(null)
    } finally {
      controllerRef.current = null
    }
  }

  function stop() {
    controllerRef.current?.abort()
  }

  function selectSession(id: number) {
    if (live?.busy) controllerRef.current?.abort()
    setLive(null)
    setError('')
    setSessionId(id)
  }

  function newChat() {
    if (live?.busy) controllerRef.current?.abort()
    setLive(null)
    setError('')
    setSessionId(null)
  }

  async function deleteSession() {
    if (sessionId === null) return
    setDeleting(true)
    try {
      await apiSend(`/sessions/${sessionId}`, 'DELETE')
      setSessionId(null)
      setConfirmDelete(false)
      await qc.invalidateQueries({ queryKey: ['sessions'] })
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setDeleting(false)
    }
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-line bg-surface px-6">
        <div>
          <div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / 问答</div>
          <h1 className="text-[17px] font-semibold tracking-tight">向知识库提问</h1>
          {docIds.length > 0 && (
            <div className="mt-0.5 text-[11px] text-accent">范围：仅已选 {docIds.length} 篇文档</div>
          )}
        </div>
        <Button variant="outline" size="sm" onClick={newChat}><MessageSquarePlus className="h-3.5 w-3.5" />新对话</Button>
      </header>

      <div className="grid min-h-0 flex-1 grid-cols-[260px_minmax(0,1fr)]">
        <aside className="min-h-0 border-r border-line bg-surface">
          <div className="flex items-center justify-between px-4 pb-2 pt-4">
            <span className="text-[10px] font-semibold uppercase tracking-[0.16em] text-muted/80">会话记录</span>
            <button className="text-[11px] text-muted hover:text-danger" onClick={() => setConfirmDelete(true)} disabled={sessionId === null} title="删除当前会话" aria-label="删除当前会话">
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="h-[calc(100%-44px)] overflow-y-auto px-2 pb-3">
            {sessionsQuery.isLoading && <div className="space-y-2 p-2"><Skeleton className="h-10 w-full" /><Skeleton className="h-10 w-full" /></div>}
            {sessionsQuery.data?.sessions?.map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => selectSession(s.id)}
                className={cn(
                  'mb-1 block w-full rounded-lg px-3 py-2.5 text-left transition-colors',
                  sessionId === s.id ? 'bg-accent-soft text-accent' : 'text-muted hover:bg-muted-bg hover:text-ink',
                )}
              >
                <div className="line-clamp-1 text-[12.5px] font-medium">{s.title || '未命名会话'}</div>
                <div className="mt-1 text-[10.5px] opacity-70">{s.n ?? 0} 条消息 · {s.created_at?.slice(0, 10) ?? ''}</div>
              </button>
            ))}
            {sessionsQuery.data?.sessions?.length === 0 && (
              <div className="p-3 text-[11px] leading-5 text-muted">还没有会话。问第一个问题，会自动新建。</div>
            )}
          </div>
        </aside>

        <section className="flex min-h-0 flex-col">
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-5">
            {messages.length === 0 && !live && (
              <EmptyState icon={MessageSquarePlus} title="问点什么" description="回答会带引用来源；多轮对话会记住上下文。" />
            )}
            {messages.map((m, index) => (
              <MessageBubble key={index} role={m.role} content={m.content} sources={m.sources} />
            ))}
            {live && (
              <>
                <MessageBubble role="user" content={live.question} />
                <MessageBubble role="assistant" content={live.answer || (live.busy ? '思考中…' : '')} sources={live.sources} />
              </>
            )}
            {messagesQuery.isError && <div className="text-sm text-danger">会话加载失败：{String(messagesQuery.error)}</div>}
            {error && <div className="my-3 rounded-xl border border-danger/20 bg-danger-soft px-4 py-3 text-sm text-danger">发送失败：{error}</div>}
          </div>

          <div className="shrink-0 border-t border-line bg-surface p-4">
            <div className="mx-auto flex max-w-3xl items-end gap-2 rounded-2xl border border-line bg-canvas/60 p-2 focus-within:border-accent/40 focus-within:ring-2 focus-within:ring-accent/10">
              <textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    void send()
                  }
                }}
                rows={2}
                placeholder="向你的知识库提问…"
                className="min-h-[44px] flex-1 resize-none bg-transparent px-2 py-1.5 text-sm outline-none placeholder:text-muted/70"
              />
              {live?.busy ? (
                <Button variant="outline" size="icon" onClick={stop} title="停止生成"><Square className="h-3.5 w-3.5" /></Button>
              ) : (
                <Button size="icon" onClick={() => void send()} disabled={!input.trim() || live?.busy} title="发送"><Send className="h-3.5 w-3.5" /></Button>
              )}
            </div>
            <div className="mx-auto mt-2 max-w-3xl text-center text-[10.5px] text-muted">AI 回答基于本地知识库检索增强生成，请注意核对重要信息。</div>
          </div>
        </section>
      </div>
      <ConfirmDialog
        open={confirmDelete}
        title="删除当前会话？"
        description="会话消息会从列表中移除，此操作不可撤销。"
        confirmLabel="删除"
        danger
        busy={deleting}
        onCancel={() => setConfirmDelete(false)}
        onConfirm={() => void deleteSession()}
      />
    </div>
  )
}

function MessageBubble({ role, content, sources }: { role: string; content: string; sources?: SourceItem[] }) {
  const isUser = role === 'user'
  return (
    <div className={cn('mx-auto mb-4 max-w-3xl rounded-2xl px-4 py-3', isUser ? 'bg-[#f8fbff] border border-blue-100' : 'bg-surface border border-line')}>
      <div className="mb-1.5 flex items-center gap-2 text-[11px] font-semibold text-muted">
        <span className={cn('h-1.5 w-1.5 rounded-full', isUser ? 'bg-blue-400' : 'bg-accent')} />
        {isUser ? '你' : 'AI 助手'}
      </div>
      {isUser ? (
        <div className="whitespace-pre-wrap text-sm leading-7 text-ink">{content}</div>
      ) : content ? (
        <MarkdownContent>{content}</MarkdownContent>
      ) : (
        <div className="text-sm text-muted">生成中…</div>
      )}
      {!isUser && sources && sources.length > 0 && (
        <div className="mt-4 space-y-2 border-t border-line pt-3">
          <div className="text-[11px] font-semibold text-muted">参考知识片段（{sources.length}）</div>
          {sources.map((source, i) => (
            <div key={i} className="rounded-lg border border-line bg-canvas/60 px-3 py-2 text-[11.5px] leading-5 text-muted">
              <span className="mr-1 font-medium text-ink">[{source.n ?? i + 1}]</span>
              <span className="font-medium text-ink/80">{source.title || '未命名来源'}</span>
              <span>：{source.snippet || source.content || ''}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
