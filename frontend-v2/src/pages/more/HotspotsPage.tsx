import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Flame } from 'lucide-react'
import { apiGet, apiSend } from '../../api/client'
import { Badge, Button, EmptyState, Skeleton } from '../../components/ui'

interface HotspotItem { id: number; document_id?: number | null; source_id?: string; [key: string]: unknown }
interface Hotspot {
  title: string; url: string; score: number; sources: string[]; count: number
  published_at?: string; document_id?: number | null; items?: HotspotItem[]
}
interface HotspotsResponse { total_items: number; total_clusters: number; hotspots: Hotspot[] }

export function HotspotsPage() {
  const qc = useQueryClient()
  const [hours, setHours] = useState(24)
  const [msg, setMsg] = useState('')
  const [ingesting, setIngesting] = useState<string | null>(null)
  const query = useQuery({
    queryKey: ['hotspots', hours],
    queryFn: () => apiGet<HotspotsResponse>(`/hotspots?hours=${hours}&limit=30`),
  })
  async function ingest(h: Hotspot) {
    const item = h.items?.[0]
    if (!item) return
    setIngesting(h.title)
    try {
      await apiSend(`/hotspots/items/${item.id}/ingest`, 'POST', { text: '' })
      setMsg(`已提交收录：${h.title.slice(0, 40)}…（后台抓正文/分块/笔记）`)
      await qc.invalidateQueries({ queryKey: ['hotspots'] })
    } catch (e) { setMsg('收录失败：' + (e as Error).message) } finally { setIngesting(null) }
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="h-16 shrink-0 border-b border-line bg-surface px-6 pt-3">
        <div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / 热点</div>
        <h1 className="text-[17px] font-semibold tracking-tight">AI 热点</h1>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <div className="mx-auto max-w-4xl space-y-3">
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
            <span className="rounded-full bg-muted-bg px-2.5 py-1">近 {hours}h 原始资讯 {query.data?.total_items ?? '—'}</span>
            <span className="rounded-full bg-muted-bg px-2.5 py-1">热点事件 {query.data?.total_clusters ?? '—'}</span>
            <select value={hours} onChange={(e) => setHours(Number(e.target.value))} className="ml-auto h-8 rounded-lg border border-line bg-surface px-2">
              {[6, 12, 24, 48, 72].map((h) => <option key={h} value={h}>近 {h} 小时</option>)}
            </select>
          </div>
          {msg && <div className="rounded-lg bg-accent-soft px-3 py-2 text-xs text-accent">{msg}</div>}
          {query.isLoading && <div className="space-y-2"><Skeleton className="h-20 w-full" /><Skeleton className="h-20 w-full" /></div>}
          {!query.isLoading && query.data?.hotspots.map((h) => (
            <div key={h.url} className="rounded-xl border border-line bg-surface p-3.5">
              <div className="flex flex-wrap items-start gap-3">
                <div className="min-w-0 flex-1">
                  <a href={h.url} target="_blank" rel="noreferrer" className="text-[13px] font-medium leading-5 text-ink hover:text-accent">{h.title}</a>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[10.5px] text-muted">
                    {h.sources.map((s) => <Badge key={s}>{s}</Badge>)}
                    <span>多源 {h.count} 条</span><span>热度 {Number(h.score).toFixed(2)}</span>
                    {h.published_at && <span>{h.published_at.slice(0, 16).replace('T', ' ')}</span>}
                  </div>
                </div>
                {h.document_id ? <Badge variant="success">已收录</Badge> : (
                  <Button variant="outline" size="sm" onClick={() => void ingest(h)} disabled={ingesting === h.title}>
                    {ingesting === h.title ? '提交中…' : '收录到知识库'}
                  </Button>
                )}
              </div>
            </div>
          ))}
          {!query.isLoading && query.data?.hotspots.length === 0 && <EmptyState icon={Flame} title="这个时间窗口没有热点" />}
        </div>
      </div>
    </div>
  )
}
