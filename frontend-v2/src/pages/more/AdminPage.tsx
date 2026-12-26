import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Users } from 'lucide-react'
import { apiGet, apiSend } from '../../api/client'
import { Badge, Button, Skeleton } from '../../components/ui'
import { ConfirmDialog } from '../../components/Dialog'

interface UserItem { id: number; username: string; is_admin: number | boolean; disabled: number | boolean; created_at?: string }

export function AdminPage() {
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [admin, setAdmin] = useState(false)
  const [deleteTarget, setDeleteTarget] = useState<UserItem | null>(null)
  const [deleting, setDeleting] = useState(false)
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
  async function removeUser(u: UserItem | null) {
    if (!u) return
    setDeleting(true)
    try { await apiSend(`/auth/users/${u.id}`, 'DELETE'); setMsg('用户已删除'); setDeleteTarget(null); await reload() }
    catch (e) { setMsg('删除失败：' + (e as Error).message) }
    finally { setDeleting(false) }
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
                  {u.username !== 'local' && <Button variant="ghost" size="sm" onClick={() => setDeleteTarget(u)}>删除</Button>}
                </div>
              </div>
            ))}
          </section>
        </div>
      </div>
      <ConfirmDialog
        open={deleteTarget !== null}
        title={deleteTarget ? `删除用户「${deleteTarget.username}」？` : '删除用户？'}
        description="删除后该用户将无法登录；此操作不可撤销。"
        confirmLabel="删除用户"
        danger
        busy={deleting}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void removeUser(deleteTarget)}
      />
    </div>
  )
}
