import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Bell, CheckCheck, Flame, Trash2, Users } from 'lucide-react'
import { apiGet, apiSend } from '../api/client'
import { Badge, Button, EmptyState, Skeleton } from '../components/ui'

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

interface NotificationItem { id: number; text: string; read: number | boolean; created_at?: string }

export function NotificationsPage() {
  const qc = useQueryClient()
  const query = useQuery({ queryKey: ['notifications'], queryFn: () => apiGet<{ notifications: NotificationItem[] }>('/notifications') })
  async function reload() { await qc.invalidateQueries({ queryKey: ['notifications'] }); await qc.invalidateQueries({ queryKey: ['notifications-unread'] }) }
  async function markRead(id: number) { await apiSend(`/notifications/${id}/read`, 'POST'); await reload() }
  async function readAll() { await apiSend('/notifications/read-all', 'POST'); await reload() }
  async function remove(id: number) { await apiSend(`/notifications/${id}`, 'DELETE'); await reload() }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-line bg-surface px-6">
        <div><div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / 通知</div><h1 className="text-[17px] font-semibold tracking-tight">通知中心</h1></div>
        <Button variant="outline" size="sm" onClick={() => void readAll()}><CheckCheck className="h-3.5 w-3.5" />全部已读</Button>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <div className="mx-auto max-w-3xl space-y-2">
          {query.isLoading && <div className="space-y-2"><Skeleton className="h-16 w-full" /><Skeleton className="h-16 w-full" /></div>}
          {query.data?.notifications.map((n) => (
            <div key={n.id} className={`rounded-xl border p-3.5 ${n.read ? 'border-line bg-surface' : 'border-accent/25 bg-accent-soft/50'}`}>
              <div className="flex items-start gap-2">
                <Bell className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${n.read ? 'text-muted' : 'text-accent'}`} />
                <div className="min-w-0 flex-1">
                  <div className="whitespace-pre-wrap text-[12.5px] leading-5 text-ink">{n.text}</div>
                  <div className="mt-1 text-[10.5px] text-muted">{n.created_at?.slice(0, 19).replace('T', ' ') || ''}</div>
                </div>
                <div className="flex shrink-0 gap-1">
                  {!n.read && <Button variant="ghost" size="sm" onClick={() => void markRead(n.id)}>已读</Button>}
                  <Button variant="ghost" size="icon" onClick={() => void remove(n.id)} title="删除"><Trash2 className="h-3.5 w-3.5" /></Button>
                </div>
              </div>
            </div>
          ))}
          {!query.isLoading && query.data?.notifications.length === 0 && <EmptyState icon={Bell} title="没有通知" />}
        </div>
      </div>
    </div>
  )
}

interface UserItem { id: number; username: string; is_admin: number | boolean; disabled: number | boolean; created_at?: string }

export function AdminPage() {
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [admin, setAdmin] = useState(false)
  const query = useQuery({ queryKey: ['auth-users'], queryFn: () => apiGet<{ users: UserItem[] }>('/auth/users') })
  async function reload() { await qc.invalidateQueries({ queryKey: ['auth-users'] }); await qc.invalidateQueries({ queryKey: ['auth-status'] }) }
  async function create() {
    if (!username.trim() || !password) { setMsg('请填用户名和密码'); return }
    try { await apiSend('/auth/users', 'POST', { username: username.trim(), password, is_admin: admin }); setUsername(''); setPassword(''); setAdmin(false); setMsg('用户已创建'); await reload() }
    catch (e) { setMsg('创建失败：' + (e as Error).message) }
  }
  async function patch(u: UserItem, patchBody: Record<string, unknown>) {
    await apiSend(`/auth/users/${u.id}`, 'PATCH', patchBody); await reload()
  }
  async function resetPassword(u: UserItem) {
    const pwd = prompt(`给 ${u.username} 设置新密码：`)
    if (!pwd) return
    try { await apiSend(`/auth/users/${u.id}/reset-password`, 'POST', { new_password: pwd }); setMsg(`已重置 ${u.username} 的密码`) }
    catch (e) { setMsg('重置失败：' + (e as Error).message) }
  }
  async function forceLogout(u: UserItem) {
    try { await apiSend(`/auth/users/${u.id}/force-logout`, 'POST'); setMsg(`已强制 ${u.username} 下线`) }
    catch (e) { setMsg('操作失败：' + (e as Error).message) }
  }
  async function removeUser(u: UserItem) {
    if (!confirm(`删除用户 ${u.username}？`)) return
    try { await apiSend(`/auth/users/${u.id}`, 'DELETE'); setMsg('用户已删除'); await reload() }
    catch (e) { setMsg('删除失败：' + (e as Error).message) }
  }
  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="h-16 shrink-0 border-b border-line bg-surface px-6 pt-3">
        <div className="text-[11px] font-medium uppercase tracking-[0.16em] text-muted">工作台 / 管理</div>
        <h1 className="text-[17px] font-semibold tracking-tight">用户管理</h1>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto p-5">
        <div className="mx-auto max-w-3xl space-y-4">
          <section className="rounded-2xl border border-line bg-surface p-4">
            <div className="text-sm font-semibold">新增用户</div>
            <div className="mt-3 flex flex-wrap gap-2">
              <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="用户名" className="h-9 flex-1 rounded-lg border border-line px-3 text-sm" />
              <input value={password} onChange={(e) => setPassword(e.target.value)} type="password" placeholder="密码" className="h-9 flex-1 rounded-lg border border-line px-3 text-sm" />
              <label className="flex items-center gap-1 text-xs text-muted"><input type="checkbox" checked={admin} onChange={(e) => setAdmin(e.target.checked)} />管理员</label>
              <Button size="sm" onClick={() => void create()}>创建</Button>
            </div>
            {msg && <div className="mt-2 text-xs text-muted">{msg}</div>}
          </section>
          <section className="space-y-2">
            {query.isLoading && <Skeleton className="h-14 w-full" />}
            {query.isError && <div className="text-xs text-danger">加载用户失败：{String(query.error)}</div>}
            {query.data?.users.map((u) => (
              <div key={u.id} className="flex items-center gap-2 rounded-xl border border-line bg-surface px-3 py-2.5">
                <Users className="h-3.5 w-3.5 text-muted" />
                <span className="text-sm font-medium">{u.username} <span className="text-[10.5px] font-normal text-muted">#{u.id}</span></span>
                {u.is_admin ? <Badge variant="accent">管理员</Badge> : null}
                {u.disabled ? <Badge variant="danger">已禁用</Badge> : null}
                <div className="ml-auto flex gap-1">
                  <Button variant="outline" size="sm" onClick={() => void patch(u, { disabled: !u.disabled })}>{u.disabled ? '启用' : '禁用'}</Button>
                  <Button variant="ghost" size="sm" onClick={() => void resetPassword(u)}>重置密码</Button>
                  <Button variant="ghost" size="sm" onClick={() => void forceLogout(u)}>强制下线</Button>
                  {u.username !== 'local' && <Button variant="ghost" size="sm" onClick={() => void removeUser(u)}>删除</Button>}
                </div>
              </div>
            ))}
          </section>
        </div>
      </div>
    </div>
  )
}
