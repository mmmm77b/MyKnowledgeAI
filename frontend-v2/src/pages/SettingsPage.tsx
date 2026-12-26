import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Save, Settings2 } from 'lucide-react'
import { apiGet, apiSend } from '../api/client'
import { Button, Skeleton } from '../components/ui'

interface SettingsResponse {
  model?: { provider?: string; model?: string; base_url?: string; vision?: boolean; tools?: boolean }
  retrieval?: { rerank?: boolean; semantic_chunk?: boolean; retrieval_min_score?: number }
  system?: { rate_limit?: number; rate_window?: number; auth_enabled?: boolean; mcp_servers?: number; agent_approval_tools?: string }
  account?: { id?: number; username?: string }
}
interface SystemInfo { app_version?: string; schema_version?: number; schema_latest?: number; python?: string; platform?: string; uptime_seconds?: number; data_dir?: string }
interface DbStatus { size_mb?: number; documents?: number; chunks?: number; path?: string; [key: string]: unknown }
interface Mainline { content?: string; mainline?: string; [key: string]: unknown }

export function SettingsPage() {
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const [rerank, setRerank] = useState(true)
  const [semantic, setSemantic] = useState(false)
  const [minScore, setMinScore] = useState(0.35)
  const [rateLimit, setRateLimit] = useState(120)
  const [loaded, setLoaded] = useState(false)

  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: () => apiGet<SettingsResponse>('/settings') })
  const systemQuery = useQuery({ queryKey: ['system-info'], queryFn: () => apiGet<SystemInfo>('/system/info') })
  const dbQuery = useQuery({ queryKey: ['db-status'], queryFn: () => apiGet<DbStatus>('/db/status') })
  const mainlineQuery = useQuery({ queryKey: ['mainline'], queryFn: () => apiGet<Mainline>('/profile/mainline') })

  useEffect(() => {
    const s = settingsQuery.data
    if (!s || loaded) return
    setRerank(Boolean(s.retrieval?.rerank))
    setSemantic(Boolean(s.retrieval?.semantic_chunk))
    setMinScore(Number(s.retrieval?.retrieval_min_score ?? 0.35))
    setRateLimit(Number(s.system?.rate_limit ?? 120))
    setLoaded(true)
  }, [settingsQuery.data, loaded])

  async function save() {
    setMsg('保存中…')
    try {
      await apiSend('/settings', 'PUT', {
        rerank, semantic_chunk: semantic, retrieval_min_score: minScore, rate_limit: rateLimit,
      })
      await qc.invalidateQueries({ queryKey: ['settings'] })
      setMsg('已保存，立即生效')
    } catch (e) { setMsg('保存失败：' + (e as Error).message) }
  }

  const s = settingsQuery.data
  const info = systemQuery.data
  const mainlineText = mainlineQuery.data?.content || mainlineQuery.data?.mainline || ''

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-line bg-surface px-6">
        <div>
          <div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / 设置</div>
          <h1 className="text-[17px] font-semibold tracking-tight">设置</h1>
        </div>
        <a href="../settings.html" className="text-[11px] text-muted hover:text-accent">旧版完整设置 ↗</a>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <div className="mx-auto max-w-4xl space-y-4">
          <Card title="检索" hint="改完立即生效；相关性门控只保留能回答问题的候选">
            <label className="flex items-center justify-between gap-3 rounded-lg bg-canvas/60 px-3 py-2 text-sm">
              <span>LLM 重排（rerank）</span>
              <input type="checkbox" checked={rerank} onChange={(e) => setRerank(e.target.checked)} />
            </label>
            <label className="flex items-center justify-between gap-3 rounded-lg bg-canvas/60 px-3 py-2 text-sm">
              <span>语义分块（semantic chunk）</span>
              <input type="checkbox" checked={semantic} onChange={(e) => setSemantic(e.target.checked)} />
            </label>
            <div className="grid gap-2 sm:grid-cols-2">
              <label className="rounded-lg bg-canvas/60 px-3 py-2 text-xs text-muted">最低相关度 <span className="font-medium text-ink">{minScore}</span>
                <input type="range" min="0" max="1" step="0.05" value={minScore} onChange={(e) => setMinScore(Number(e.target.value))} className="mt-1 w-full" />
              </label>
              <label className="rounded-lg bg-canvas/60 px-3 py-2 text-xs text-muted">每分钟限流次数
                <input type="number" min={0} value={rateLimit} onChange={(e) => setRateLimit(Number(e.target.value))} className="mt-1 h-8 w-full rounded-md border border-line bg-surface px-2 text-sm" />
              </label>
            </div>
            <div className="flex items-center gap-2"><Button size="sm" onClick={() => void save()}><Save className="h-3.5 w-3.5" />保存检索设置</Button>{msg && <span className="text-xs text-muted">{msg}</span>}</div>
          </Card>

          <div className="grid gap-4 sm:grid-cols-2">
            <Card title="模型（LLM）" hint="来自 GET /settings.model">
              {s?.model ? (
                <div className="space-y-1 text-xs text-muted">
                  <div>provider：<span className="text-ink">{s.model.provider || '—'}</span></div>
                  <div>model：<span className="text-ink">{s.model.model || '—'}</span></div>
                  <div className="break-all">base_url：<span className="text-ink">{s.model.base_url || '—'}</span></div>
                  <div>视觉：{s.model.vision ? '支持' : '否'} · 工具：{s.model.tools ? '支持' : '否'}</div>
                </div>
              ) : <Skeleton className="h-16 w-full" />}
            </Card>
            <Card title="系统信息" hint="来自 GET /system/info / db/status">
              {info ? (
                <div className="space-y-1 text-xs text-muted">
                  <div>版本：<span className="text-ink">{info.app_version || '—'}</span> · schema v{info.schema_version} / v{info.schema_latest}</div>
                  <div>Python：{info.python || '—'}</div>
                  <div>数据目录：<span className="break-all text-ink">{info.data_dir || '—'}</span></div>
                  {dbQuery.data && <div>数据库：{dbQuery.data.size_mb ?? '—'} MB · 文档 {dbQuery.data.documents ?? '—'} · 片段 {dbQuery.data.chunks ?? '—'}</div>}
                </div>
              ) : <Skeleton className="h-16 w-full" />}
            </Card>
          </div>

          <Card title="长期主线" hint="来自 GET /profile/mainline（只读）">
            {mainlineQuery.isLoading ? <Skeleton className="h-14 w-full" /> : <pre className="max-h-48 overflow-auto whitespace-pre-wrap text-xs leading-6 text-muted">{mainlineText || '尚未设置主线记忆。'}</pre>}
          </Card>

          <div className="flex items-center gap-2 text-[11px] text-muted"><Settings2 className="h-3.5 w-3.5" />更多设置（邮件、MCP、备份等）暂在旧版完整设置里。</div>
        </div>
      </div>
    </div>
  )
}

function Card({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-surface p-4">
      <div className="text-sm font-semibold">{title}</div>
      {hint && <div className="mb-3 mt-0.5 text-[11px] text-muted">{hint}</div>}
      <div className="space-y-2">{children}</div>
    </section>
  )
}
