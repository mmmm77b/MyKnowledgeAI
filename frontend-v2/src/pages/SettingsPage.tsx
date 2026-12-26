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
interface LlmCfg { base_url?: string; model?: string; api_key?: string; key_set?: boolean; [key: string]: unknown }
interface BackupItem { name: string; size?: number; created_at?: string }

export function SettingsPage() {
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const [rerank, setRerank] = useState(true)
  const [semantic, setSemantic] = useState(false)
  const [minScore, setMinScore] = useState(0.35)
  const [rateLimit, setRateLimit] = useState(120)
  const [loaded, setLoaded] = useState(false)
  const [llmBase, setLlmBase] = useState('')
  const [llmModel, setLlmModel] = useState('')
  const [llmKey, setLlmKey] = useState('')
  const [llmMsg, setLlmMsg] = useState('')
  const [authEnabled, setAuthEnabled] = useState(false)
  const [oldPwd, setOldPwd] = useState('')
  const [newPwd, setNewPwd] = useState('')
  const [pwdMsg, setPwdMsg] = useState('')
  const [backupMsg, setBackupMsg] = useState('')

  const settingsQuery = useQuery({ queryKey: ['settings'], queryFn: () => apiGet<SettingsResponse>('/settings') })
  const systemQuery = useQuery({ queryKey: ['system-info'], queryFn: () => apiGet<SystemInfo>('/system/info') })
  const dbQuery = useQuery({ queryKey: ['db-status'], queryFn: () => apiGet<DbStatus>('/db/status') })
  const mainlineQuery = useQuery({ queryKey: ['mainline'], queryFn: () => apiGet<Mainline>('/profile/mainline') })
  const llmQuery = useQuery({ queryKey: ['llm-config'], queryFn: () => apiGet<LlmCfg>('/llm/config') })
  const backupsQuery = useQuery({ queryKey: ['db-backups'], queryFn: () => apiGet<{ backups: BackupItem[] }>('/db/backups') })
  const authQuery = useQuery({ queryKey: ['auth-status'], queryFn: () => apiGet<{ auth_enabled?: boolean }>('/auth/status') })

  useEffect(() => {
    const s = settingsQuery.data
    if (!s || loaded) return
    setRerank(Boolean(s.retrieval?.rerank))
    setSemantic(Boolean(s.retrieval?.semantic_chunk))
    setMinScore(Number(s.retrieval?.retrieval_min_score ?? 0.35))
    setRateLimit(Number(s.system?.rate_limit ?? 120))
    setLoaded(true)
  }, [settingsQuery.data, loaded])
  useEffect(() => {
    const cfg = llmQuery.data
    if (cfg) { setLlmBase(cfg.base_url || ''); setLlmModel(cfg.model || '') }
  }, [llmQuery.data])
  useEffect(() => setAuthEnabled(Boolean(authQuery.data?.auth_enabled)), [authQuery.data])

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

  async function saveLlm() {
    setLlmMsg('保存中…')
    try {
      await apiSend('/llm/config', 'PUT', { base_url: llmBase.trim(), model: llmModel.trim(), api_key: llmKey.trim() })
      setLlmKey('')
      await qc.invalidateQueries({ queryKey: ['llm-config'] })
      await qc.invalidateQueries({ queryKey: ['settings'] })
      setLlmMsg('已保存 LLM 配置')
    } catch (e) { setLlmMsg('保存失败：' + (e as Error).message) }
  }
  async function testLlm() {
    setLlmMsg('测试中…')
    try {
      const res = await apiSend<{ ok?: boolean; message?: string; reply?: string; error?: string }>('/llm/test', 'POST')
      setLlmMsg(res.ok === false ? ('测试失败：' + (res.error || res.message || '')) : ('测试成功' + (res.reply ? '：' + res.reply : '')))
    } catch (e) { setLlmMsg('测试失败：' + (e as Error).message) }
  }
  async function backupNow() {
    setBackupMsg('备份中…')
    try { await apiSend('/db/backup', 'POST'); await qc.invalidateQueries({ queryKey: ['db-backups'] }); setBackupMsg('已创建备份') }
    catch (e) { setBackupMsg('备份失败：' + (e as Error).message) }
  }
  async function restoreBackup(name: string) {
    if (!confirm(`从备份「${name}」恢复？会覆盖当前数据库！`)) return
    setBackupMsg('恢复中…')
    try { await apiSend('/db/restore', 'POST', { name }); setBackupMsg('恢复完成，请刷新页面'); await qc.invalidateQueries() }
    catch (e) { setBackupMsg('恢复失败：' + (e as Error).message) }
  }
  async function vacuum() {
    setBackupMsg('VACUUM 中…')
    try { await apiSend('/db/vacuum', 'POST'); setBackupMsg('VACUUM 完成') } catch (e) { setBackupMsg('失败：' + (e as Error).message) }
  }
  async function changePassword() {
    if (!newPwd) { setPwdMsg('请输入新密码'); return }
    setPwdMsg('提交中…')
    try { await apiSend('/auth/password', 'POST', { old_password: oldPwd, new_password: newPwd }); setOldPwd(''); setNewPwd(''); setPwdMsg('密码已修改') }
    catch (e) { setPwdMsg('失败：' + (e as Error).message) }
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

          <Card title="LLM 配置" hint="GET/PUT /llm/config；API Key 留空保存时保持原值">
            <div className="grid gap-2 sm:grid-cols-2">
              <input value={llmBase} onChange={(e) => setLlmBase(e.target.value)} placeholder="base_url（如 http://localhost:11434/v1）" className="h-9 rounded-lg border border-line px-2.5 text-xs" />
              <input value={llmModel} onChange={(e) => setLlmModel(e.target.value)} placeholder="model" className="h-9 rounded-lg border border-line px-2.5 text-xs" />
              <input value={llmKey} onChange={(e) => setLlmKey(e.target.value)} type="password" placeholder="api_key（可留空）" className="h-9 rounded-lg border border-line px-2.5 text-xs" />
              <div className="flex items-center gap-2"><Button size="sm" onClick={() => void saveLlm()}>保存 LLM 配置</Button><Button size="sm" variant="outline" onClick={() => void testLlm()}>测试连接</Button>{llmMsg && <span className="text-[11px] text-muted">{llmMsg}</span>}</div>
            </div>
          </Card>

          <Card title="数据库备份" hint="GET /db/backups；POST /db/backup /db/restore /db/vacuum">
            <div className="flex flex-wrap items-center gap-2"><Button size="sm" onClick={() => void backupNow()}>立即备份</Button><Button size="sm" variant="outline" onClick={() => void vacuum()}>VACUUM</Button>{backupMsg && <span className="text-[11px] text-muted">{backupMsg}</span>}</div>
            <div className="mt-2 max-h-48 space-y-1 overflow-y-auto">{backupsQuery.data?.backups?.slice(0, 8).map((b) => (
              <div key={b.name} className="flex items-center gap-2 rounded-lg bg-canvas/60 px-2 py-1.5 text-[10.5px] text-muted">
                <span className="min-w-0 flex-1 truncate">{b.name}</span><span>{Math.round((b.size || 0) / 1024 / 1024)}MB</span>
                <button className="text-accent" onClick={() => void restoreBackup(b.name)}>恢复</button>
              </div>
            ))}</div>
          </Card>

          {authEnabled && (
            <Card title="修改密码" hint="POST /auth/password">
              <div className="flex flex-wrap gap-2"><input value={oldPwd} onChange={(e) => setOldPwd(e.target.value)} type="password" placeholder="旧密码" className="h-9 rounded-lg border border-line px-2.5 text-xs" /><input value={newPwd} onChange={(e) => setNewPwd(e.target.value)} type="password" placeholder="新密码" className="h-9 rounded-lg border border-line px-2.5 text-xs" /><Button size="sm" onClick={() => void changePassword()}>修改密码</Button>{pwdMsg && <span className="text-[11px] text-muted">{pwdMsg}</span>}</div>
            </Card>
          )}

          <Card title="长期主线" hint="来自 GET /profile/mainline（只读）">
            {mainlineQuery.isLoading ? <Skeleton className="h-14 w-full" /> : <pre className="max-h-48 overflow-auto whitespace-pre-wrap text-xs leading-6 text-muted">{mainlineText || '尚未设置主线记忆。'}</pre>}
          </Card>

          <div className="flex items-center gap-2 text-[11px] text-muted"><Settings2 className="h-3.5 w-3.5" />邮件 SMTP / MCP 等更多设置仍在旧版完整设置里。</div>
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
